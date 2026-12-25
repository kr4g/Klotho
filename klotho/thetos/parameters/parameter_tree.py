"""
Hierarchical parameter storage synchronized with rhythm tree structure.

This module provides ``ParameterTree``, a tree data structure that mirrors the
shape of a ``RhythmTree`` and stores per-node musical parameter values
(frequencies, amplitudes, etc.) with automatic inheritance.

The parameter behavior is implemented as a :class:`ParameterLayer` (owning the
pfield/mfield key sets, per-node overrides, instrument bindings, and the
effective-value cache) plus a :class:`ParameterApiMixin` that exposes the public
parameter API on any tree the layer is attached to. This lets a single tree
carry both rhythmic and parametric data (see ``CompositionalTree``) without
maintaining two mirrored trees.

Storage model: overrides are stored only at the node where set. Effective
values (inherited from ancestors) are computed on read and cached for O(1)
subsequent reads.

Namespaces: pfields (synth controls) and mfields (engine meta-fields such
as ``group``, the routing track) are TWO namespaces, not one. They share
the node payload dict, so an mfield is stored under a namespaced key --
see :func:`mfield_storage_key` -- and a pfield under its bare name. Before
that, both wrote the bare name and ``set_pfields(leaf, group=999.0)``
silently re-routed the leaf's audio.
"""

from ...topos.graphs.trees import Tree, TreeLayer
import copy


# Prefix marking a node-payload key as an MFIELD slot. Chosen so it cannot
# be a SynthDef control name or a Python identifier: '@' and ':' are
# illegal in both, so no legitimate field name can encode into another
# field's slot. Field names carrying it are refused outright anyway (see
# ``ParameterLayer._reject_reserved_keys``), which closes the door from the
# ``**{...}`` direction where kwargs syntax does not.
_MFIELD_PREFIX = '@mf:'


# NOTE on ``out``: it is a genuine SynthDef control (149 of the 183 bundled
# defs declare it) and it stays freely settable as an ordinary pfield. On any
# path that has a track the scheduler re-points it to the track's own bus, so
# an authored value is overwritten there and honored only on the bare
# track-less path; ``speaker`` is the supported way to choose a loudspeaker.
# Refusing ``out`` at the write doors is a possible future guard, deliberately
# not built now.


def mfield_storage_key(name):
    """Node-payload key under which the mfield *name* is stored.

    pfields keep their bare name in the payload -- they are the open
    namespace, they mirror SynthDef controls, and raw reads like
    ``uc._rt[leaf]['freq']`` are an established idiom. mfields are the
    small closed engine namespace, so they are the side that moves.
    """
    return _MFIELD_PREFIX + name


def _describe_instrument(instrument):
    """Short name for an instrument in an error message: its class and name."""
    name = getattr(instrument, 'name', None)
    kind = type(instrument).__name__
    return f"{kind} {name!r}" if name is not None else kind


def _declared_pfield_groups(instrument, origin=None):
    """Yield ``(origin, names)`` for every pfield name *instrument* can put on an event.

    For an ``Instrument`` or ``Effect`` that is its own ``pfields``. A
    ``Kit``'s own ``pfields`` are only its default member's plus the
    selector, yet each member's defaults reach the events of the leaves that
    select it (``_resolve_kit_member`` in ``compositional.py``), so every
    member is walked too, at any depth. Members come first, so that an error
    names the member that declared a name rather than the kit around it.
    A str reference carries no pfields and yields nothing.
    """
    from ..instruments.base import Kit
    if origin is None:
        origin = _describe_instrument(instrument)
    if isinstance(instrument, Kit):
        for key, member in instrument.members.items():
            yield from _declared_pfield_groups(
                member,
                f"member {key!r} ({_describe_instrument(member)}) of {origin}")
    pfields = getattr(instrument, 'pfields', None)
    if pfields is not None:
        yield origin, list(pfields.keys())


def is_mfield_storage_key(key):
    """True when a node-payload key is an mfield slot."""
    return type(key) is str and key.startswith(_MFIELD_PREFIX)


def mfield_name(storage_key):
    """The plain mfield name behind a storage key (inverse of
    :func:`mfield_storage_key`)."""
    return storage_key[len(_MFIELD_PREFIX):]


class RealTimeLayer(TreeLayer):
    """Declares the real onset/duration a temporal unit derives for every node.

    ``real_onset``/``real_duration`` are computed by the ``TemporalUnit``
    that owns the tree (from tempo, beat and the rhythm layer's metric
    values) and served by every node view, but they are never stored on a
    node, so no layer that writes the payload owns them. Ruling R39 makes
    them access-only all the same: a pfield of that name used to be
    accepted, appeared as an ``events`` column reading the authored value,
    and moved nothing in time. Naming them as this layer's ``derived_keys``
    puts them in :meth:`ParameterLayer.reserved_keys`, which is how every
    field door learns to refuse them. Every hook is the base no-op.

    Attached by ``CompositionalTree``, the one tree that carries both a
    unit's rhythm and its fields. A bare ``RhythmTree`` has no field door
    to guard, and a bare ``ParameterTree`` has no time.
    """

    derived_keys = frozenset({'real_onset', 'real_duration'})


class EnvelopeValue(float):
    """A number an envelope wrote into a note, and which envelope wrote it.

    An ordinary ``float`` to whoever reads it. ``env_id`` is the author, and
    it sits in the value so that it goes wherever the value goes: through a
    move, a split, a copy or a pickle, with no second record to keep in step.
    Any other write replaces it, so a note's value is an envelope's exactly
    when the envelope was the last to write it.
    """

    __slots__ = ('env_id',)

    def __new__(cls, value, env_id):
        self = super().__new__(cls, value)
        self.env_id = env_id
        return self

    def __reduce__(self):
        return EnvelopeValue, (float(self), self.env_id)


def plain_value(value):
    """*value* without its author: what a composer passing it on means."""
    return float(value) if type(value) is EnvelopeValue else value


class ParameterLayer(TreeLayer):
    """Layer owning per-node parameter/meta overrides, instruments, and the
    effective-value cache. Setting a value on a node makes it effective for all
    descendants via inheritance resolution."""

    def __init__(self):
        self._pfields = set()
        self._mfields = set()
        self._node_instruments = {}
        self._effective_cache = None
        self._instruments_version = 0
        # The instrument object that last passed set_instrument's
        # reserved-name check (identity, not equality: two kits with the
        # same default member compare equal). Not copied by clone_state.
        self._instrument_checked = None

    @property
    def owned_keys(self):
        """frozenset : Node-payload keys this layer writes.

        The STORAGE keys, not the field names: mfields live under
        :func:`mfield_storage_key`. This is what another layer would have
        to avoid to share the payload safely, which is the question
        ``owned_keys`` answers.
        """
        return self.storage_keys()

    def invalidate(self, tree):
        """Drop the effective-value cache (rebuilt lazily on the next read)."""
        self._effective_cache = None

    def _drop_key_memos(self):
        """Forget the frozen key views.

        The memos below key on registry SIZE, which is sound while keys
        are only ever added. The clone/adopt hooks REPLACE a registry
        wholesale, so a same-sized replacement would be served the old
        view; they call this instead of relying on the size check.
        """
        self._pfields_frozen = None
        self._mfields_frozen = None
        self._field_order = None
        self._mfield_storage_frozen = None
        self._storage_keys_frozen = None

    def pfields_frozen(self):
        """frozenset view of registered pfield names, memoized on the
        registry size (keys are only ever added, never removed)."""
        cached = getattr(self, '_pfields_frozen', None)
        if cached is not None and len(cached) == len(self._pfields):
            return cached
        cached = frozenset(self._pfields)
        self._pfields_frozen = cached
        return cached

    def field_order(self):
        """``(pfield names, mfield names)``, each sorted, memoized like the views.

        Iterate over these wherever the ORDER can show: which field a random
        draw goes to, and the key order of what is handed on. A set of
        strings has another order in every Python process, so a seeded piece
        gave amp, pan and freq each other's draws in the next session
        (PARAM-1).
        """
        sizes = (len(self._pfields), len(self._mfields))
        cached = getattr(self, '_field_order', None)
        if cached is None or cached[0] != sizes:
            cached = (sizes, (tuple(sorted(self._pfields)), tuple(sorted(self._mfields))))
            self._field_order = cached
        return cached[1]

    def mfields_frozen(self):
        """frozenset view of registered mfield names (see pfields_frozen)."""
        cached = getattr(self, '_mfields_frozen', None)
        if cached is not None and len(cached) == len(self._mfields):
            return cached
        cached = frozenset(self._mfields)
        self._mfields_frozen = cached
        return cached

    def mfield_storage_keys(self):
        """frozenset of the payload keys the registered mfields occupy."""
        cached = getattr(self, '_mfield_storage_frozen', None)
        if cached is not None and len(cached) == len(self._mfields):
            return cached
        cached = frozenset(mfield_storage_key(k) for k in self._mfields)
        self._mfield_storage_frozen = cached
        return cached

    def storage_keys(self):
        """frozenset of every node-payload key this layer owns.

        pfield names verbatim plus the encoded mfield slots. This is the
        set every raw-payload filter in the codebase must use; filtering
        on ``pfields | mfields`` (the NAMES) would silently drop every
        mfield now that they are namespaced.
        """
        sizes = (len(self._pfields), len(self._mfields))
        cached = getattr(self, '_storage_keys_frozen', None)
        if cached is not None and cached[0] == sizes:
            return cached[1]
        keys = frozenset(self._pfields) | self.mfield_storage_keys()
        self._storage_keys_frozen = (sizes, keys)
        return keys

    def on_structure_changed(self, tree, scope, op):
        """Drop the effective-value cache, and any binding whose node is gone.

        A binding left on a destroyed node does not merely leak: rustworkx
        reuses freed indices, so the next insert re-attaches it to a
        brand-new note (docket RT-28). Purging here covers every deleter --
        ``prune``, ``remove_subtree``, ``graft_subtree(mode='replace')``,
        ``prune_leaves`` -- rather than one hand-rolled loop per call site.
        """
        bindings = self._node_instruments
        if bindings:
            dead = [n for n in bindings if n not in tree]
            for n in dead:
                del bindings[n]
            if dead:
                self._instruments_version = getattr(self, '_instruments_version', 0) + 1
        self._effective_cache = None

    def on_clone(self, tree):
        """Reset to empty state on a bare topology clone (no keys, no instruments)."""
        self._pfields = set()
        self._mfields = set()
        self._node_instruments = {}
        self._effective_cache = None
        self._drop_key_memos()

    def clone_state(self, source_layer, new_tree, memo):
        """Deep-copy registered keys and instrument bindings from a source layer."""
        self._pfields = set(source_layer._pfields)
        self._mfields = set(source_layer._mfields)
        self._node_instruments = copy.deepcopy(source_layer._node_instruments, memo)
        self._effective_cache = None
        self._drop_key_memos()

    def adopt_state(self, source_layer, new_tree):
        """Carry key registrations and instrument bindings into a structural
        clone. Instrument objects are shared, matching ``UC.copy()``'s
        long-standing semantics (the rebuild path re-bound the same
        instances)."""
        self._pfields = set(source_layer._pfields)
        self._mfields = set(source_layer._mfields)
        self._node_instruments = dict(source_layer._node_instruments)
        self._effective_cache = None
        self._drop_key_memos()

    def on_nodes_remapped(self, tree, mapping):
        """Move instrument bindings to the ids now holding their content.

        ``mapping`` is total over surviving ids, so a binding whose node is
        absent from it dies with that node. Rebuilt IN PLACE because callers
        hold the dict itself (``node_instruments``, ``RhythmTree._respell``).
        """
        bindings = self._node_instruments
        if bindings:
            moved = {mapping[n]: inst for n, inst in bindings.items()
                     if n in mapping}
            bindings.clear()
            bindings.update(moved)
            self._instruments_version = getattr(self, '_instruments_version', 0) + 1
        self._effective_cache = None

    # ------------------------------------------------------------------
    def _build_effective(self, tree):
        if self._effective_cache is not None:
            return
        keys = self.storage_keys()
        self._effective_cache = {}
        stack = [tree.root]
        while stack:
            node = stack.pop()
            p = tree.parent(node)
            parent_eff = self._effective_cache[p] if p is not None else {}
            raw = tree._rx[node]
            own = {k: v for k, v in raw.items() if k in keys} if isinstance(raw, dict) else {}
            self._effective_cache[node] = {**parent_eff, **own}
            for c in tree.successors(node):
                stack.append(c)

    def _patch_effective(self, tree, node):
        """Recompute the effective cache for *node*'s subtree only.

        A value write at *node* changes effective values exactly for the
        node and its descendants; the rest of the cache stays valid. Only
        callable when the cache exists (structural mutations drop it to
        None and the next read rebuilds in full).
        """
        cache = self._effective_cache
        keys = self.storage_keys()
        stack = [node]
        while stack:
            n = stack.pop()
            p = tree.parent(n)
            parent_eff = cache[p] if p is not None else {}
            raw = tree._rx[n]
            own = {k: v for k, v in raw.items() if k in keys} if isinstance(raw, dict) else {}
            cache[n] = {**parent_eff, **own}
            for c in tree.successors(n):
                stack.append(c)

    def reserved_keys(self, tree):
        """Node keys owned or derived by *tree*'s OTHER layers.

        On a ``CompositionalTree`` -- the tree a ``CompositionalUnit``
        realizes in time -- that is ``proportion``/``tied`` (the rhythm
        layer's writable keys), ``metric_duration``/``metric_onset`` (its
        derived, read-only ones) and ``real_onset``/``real_duration`` (the
        real times the unit derives on top, declared by a layer of their
        own). On a bare :class:`ParameterTree` there is no other layer, the
        set is empty, and nothing is refused: with no structural data
        sharing the node dict there is nothing a field can poison.

        Derived from the attached layers rather than hard-coded, so a tree
        that fuses some other structural layer (``HarmonicLayer``'s
        ``factor``/``ratio``) is covered by the same lock without restating
        its key set here.

        Every door that puts a name into this layer's registries, or takes a
        key out of a node payload, checks against this set (ruling R39: a
        derived key is impossible to write, not merely ignored when
        written): ``set_pfields``, ``set_mfields``, ``register_pfields``,
        ``register_mfields``, ``set_instrument``, ``graft_subtree``,
        ``remove_fields``, ``remove_pfields`` and ``remove_mfields``.
        """
        reserved = set()
        for layer in getattr(tree, '_layers', ()):
            if layer is self:
                continue
            reserved |= set(layer.owned_keys) | set(layer.derived_keys)
        return reserved

    def _reject_reserved_keys(self, tree, keys, what, origin=None):
        """Refuse field names that collide with another layer's node keys.

        *origin*, when given, names where the keys came from -- an
        instrument's pfields, a grafted tree -- because there the user did
        not type the name and needs to be told where to rename it.

        Field writes go through ``tree._write_node_data``, which bypasses
        ``normalize_attrs``/``validate_attrs`` entirely -- so without this
        the fused tree accepted ``set_pfields(leaf, proportion=5)`` in
        silence, overwrote the rhythm layer's own data, and the poisoned
        value took effect only at the NEXT structural edit, far from the
        write that caused it. The mirror door has always been shut
        (``set_node_data(leaf, amp=0.5)`` raises ``Illegal RhythmTree node
        attribute update``); this is the other half of the same lock.

        The storage sentinel is refused here too, and on EVERY tree
        including a bare :class:`ParameterTree`. A pfield literally named
        ``'@mf:group'`` would occupy the slot the mfield ``group`` lives
        in and re-open the very collision the namespacing closes. Keyword
        syntax cannot express such a name, but ``set_pfields(**{...})``
        can.
        """
        keys = list(keys)
        source = f" (declared by {origin})" if origin else ""
        remedy = (f"Rename it in {origin}." if origin
                  else "Choose a different field name.")
        smuggled = sorted(k for k in keys if is_mfield_storage_key(k))
        if smuggled:
            raise ValueError(
                f"Illegal {what} name(s) {smuggled}{source}: names beginning "
                f"with {_MFIELD_PREFIX!r} are reserved -- that prefix is how "
                f"a meta-field is stored in the node payload, so a field of "
                f"that name would share storage with the mfield it encodes "
                f"and the two namespaces would collide again. {remedy}"
            )
        reserved = self.reserved_keys(tree)
        if not reserved:
            return
        illegal = sorted(k for k in keys if k in reserved)
        if illegal:
            raise ValueError(
                f"Illegal {what} name(s) {illegal}{source}: these node keys "
                f"are owned by another layer of this tree, or derived by it, "
                f"and cannot be used as field names (reserved here: "
                f"{', '.join(sorted(reserved))}). A field door that takes one "
                f"reaches that layer's own data: a 'proportion' written as a "
                f"field silently rewrites every duration at the next "
                f"structural edit, a registered 'metric_duration' is read "
                f"back from the rhythm itself and lowered in place of the "
                f"value you authored, a 'real_onset' field moves nothing in "
                f"time, and a removed one is deleted from the rhythm. {remedy}"
            )

    def _overwrite_descendants(self, tree, node, storage_keys):
        """Clear *storage_keys* from every descendant of *node*.

        **"A set is a set" (Ryan, 2026-09-01).** A write at an ancestor
        OVERWRITES what descendants authored earlier, rather than being
        shadowed by them:

        *"we can always overwrite anything. I may have authored values to the
        leaf nodes by iterating over them, but then I may want to overwrite
        them by setting something at the root and cascading down… otherwise, a
        set is a set."*

        Before this, ``uc.leaves.set_pfields(amp=0.5)`` — which authors an
        override on EVERY leaf, and is an ordinary idiom — made the unit
        permanently deaf to a later ``root`` write: the values stayed at 0.5
        with no error and no warning. That is the "composer edits the score and
        hears the old music" failure, on the original unit, with no copy and no
        extraction involved.

        The old behaviour is still reachable deliberately: write at the
        descendants AFTER the ancestor, which is the order that expresses
        "these are the exceptions". A per-node **lock** to stop a cascade
        flowing past it was raised in the same ruling as the principled opt-out
        and is filed as its own item; it is deliberately NOT invented here.
        """
        stack = list(tree.successors(node))
        while stack:
            child = stack.pop()
            raw = tree._rx[child]
            if isinstance(raw, dict):
                for key in storage_keys:
                    raw.pop(key, None)
            stack.extend(tree.successors(child))

    def set_pfields(self, tree, node, **kwargs):
        """Register the keys and write pfield overrides at *node*.

        The write CASCADES: see :meth:`_overwrite_descendants`. A value read
        off an envelope and passed in here is the caller's from now on.
        """
        self._reject_reserved_keys(tree, kwargs.keys(), 'pfield')
        self._write_pfields(
            tree, node, {k: plain_value(v) for k, v in kwargs.items()})
        self._announce_authored(tree, node, kwargs, below=False)

    @staticmethod
    def _announce_authored(tree, node, names, below=True):
        """Tell the tree that somebody wrote, or cleared, these pfields."""
        heard = getattr(tree, '_pfields_authored', None)
        if heard is not None:
            heard(node, names, below)

    def _announce_removed(self, tree, node, names):
        """A note whose value somebody unset reads its default from now on. On
        a group nothing is announced: the notes under it kept what they had.
        """
        if not tree.out_degree(node):
            self._announce_authored(tree, node, names, below=False)

    def _write_pfields(self, tree, node, values):
        """Write as :meth:`set_pfields` does, checking and announcing nothing.

        The door an envelope writes through: what it writes keeps its author.
        """
        self._pfields.update(values)
        cache = self._effective_cache
        self._overwrite_descendants(tree, node, set(values))
        tree._write_node_data(node, values, replace=False)
        if cache is not None:
            # the write's invalidation sweep dropped the cache; restore it
            # and patch just the written subtree (read-after-write loops
            # like _distribute_to_targets would otherwise rebuild the whole
            # tree per write)
            self._effective_cache = cache
            self._patch_effective(tree, node)

    def set_mfields(self, tree, node, **kwargs):
        """Register the keys and write mfield overrides at *node*.

        Written under :func:`mfield_storage_key`, so an mfield and a
        pfield of the same name are two independent values.

        The write CASCADES: see :meth:`_overwrite_descendants`.
        """
        self._reject_reserved_keys(tree, kwargs.keys(), 'mfield')
        self._mfields.update(kwargs.keys())
        cache = self._effective_cache
        self._overwrite_descendants(
            tree, node, {mfield_storage_key(k) for k in kwargs})
        tree._write_node_data(
            node,
            {mfield_storage_key(k): plain_value(v) for k, v in kwargs.items()},
            replace=False,
        )
        if cache is not None:
            self._effective_cache = cache
            self._patch_effective(tree, node)

    def set_instrument(self, tree, node, instrument):
        """Bind *instrument* at *node* and register its pfield keys.

        Raises TypeError on any shape that cannot lower to a synth. This is
        the layer-level backstop: it catches what a distribution *callable*
        returned, which the caller-level guard never sees.

        Raises ValueError, binding and registering nothing, when the
        instrument declares a pfield named after a key another layer of
        *tree* owns or derives (see :meth:`reserved_keys`). This was the one
        registration door without that check (``LAYER-22``): an
        ``Instrument`` carrying ``metric_duration`` registered it as a
        field, the effective-value read then picked up the rhythm layer's own
        ``metric_duration`` from the node payload, and lowering sent the
        tree's timing in place of the authored value (``RETRO-117``) while
        every later ``subdivide`` refused tree-wide.

        A ``Kit`` is checked member by member, at any depth, not only
        through its own ``pfields`` (the default member's plus the
        selector): a non-default member's defaults reach every leaf that
        selects it, so a member declaring ``real_onset`` put an events column
        and a lowered value on those leaves that moved nothing in time. The
        error names the member. Only the kit's own ``pfields`` are
        registered, as before.

        An instrument's key set is fixed once it is built (its pfields are a
        fixed-key ``SafeDict``, and a kit's members are set at construction),
        so checking here, at binding, is enough.
        """
        from ..composition.compositional import _instrument_shape_error
        from ..instruments.base import Instrument, Effect
        if not isinstance(instrument, (str, Instrument, Effect)):
            raise TypeError(_instrument_shape_error(instrument))
        if hasattr(instrument, 'pfields'):
            # The outcome depends only on the instrument's key set (fixed once
            # it is built) and on this tree's reserved keys (fixed once its
            # layers are attached), so the object that passed last is not
            # walked again. Distributing one 100-member kit over 512 leaves
            # took 0.42 s with every member walked per leaf, 0.003 s before.
            if getattr(self, '_instrument_checked', None) is not instrument:
                for origin, names in _declared_pfield_groups(instrument):
                    self._reject_reserved_keys(tree, names, 'pfield',
                                               origin=origin)
                self._instrument_checked = instrument
            self._pfields.update(instrument.pfields.keys())
        self._node_instruments[node] = instrument
        self._instruments_version = getattr(self, '_instruments_version', 0) + 1

    def _resolve_governing_instrument_node(self, tree, node):
        if node in self._node_instruments:
            return node
        for ancestor in reversed(tree.branch(node)[:-1]):
            if ancestor in self._node_instruments:
                return ancestor
        return None

    def get_instrument(self, tree, node):
        """The instrument governing *node* (walks up the ancestor chain; None if unbound)."""
        governing = self._resolve_governing_instrument_node(tree, node)
        return self._node_instruments.get(governing) if governing is not None else None

    def get_pfield(self, tree, node, key):
        """Effective pfield value at *node* (inherited overrides; None when unset)."""
        if key not in self._pfields:
            return None
        self._build_effective(tree)
        return self._effective_cache[node].get(key)

    def get_mfield(self, tree, node, key):
        """Effective mfield value at *node* (inherited overrides; None when unset)."""
        if key not in self._mfields:
            return None
        self._build_effective(tree)
        return self._effective_cache[node].get(mfield_storage_key(key))

    def get(self, tree, node, key):
        """Effective value of any key at *node* (``'instrument'`` resolves the instrument).

        Namespace-blind by design -- it is the ``pt[node][key]`` idiom.
        The pfield answers when there is one, else the mfield, matching
        what ``Parametron.__getitem__`` has always done. Use
        :meth:`get_pfield` / :meth:`get_mfield` when the namespace matters.
        """
        if key == 'instrument':
            return self.get_instrument(tree, node)
        self._build_effective(tree)
        effective = self._effective_cache[node]
        value = effective.get(key) if key in self._pfields else None
        if value is None and key in self._mfields:
            value = effective.get(mfield_storage_key(key))
        return value

    def items(self, tree, node):
        """dict of all effective field values at *node*, mfields decoded.

        One flat dict, so a name registered in BOTH namespaces can only
        appear once: the mfield wins, as it does in the ``uc.events``
        column of that name. :meth:`pfield_items` / :meth:`mfield_items`
        keep them apart -- every copy path must use those, because
        splitting a merged dict by registry membership is exactly how a
        colliding name used to be written into both.
        """
        self._build_effective(tree)
        effective = self._effective_cache[node]
        merged = {k: v for k, v in effective.items()
                  if not is_mfield_storage_key(k)}
        merged.update({mfield_name(k): v for k, v in effective.items()
                       if is_mfield_storage_key(k)})
        return merged

    def pfield_items(self, tree, node):
        """dict of the effective PFIELD values at *node*."""
        self._build_effective(tree)
        return {k: v for k, v in self._effective_cache[node].items()
                if not is_mfield_storage_key(k)}

    def mfield_items(self, tree, node):
        """dict of the effective MFIELD values at *node*, keyed by plain name."""
        self._build_effective(tree)
        return {mfield_name(k): v
                for k, v in self._effective_cache[node].items()
                if is_mfield_storage_key(k)}

    def remove_fields(self, tree, node, keys):
        """Delete the given override keys at *node* (descendants revert to inherited values).

        Namespace-blind: a name is removed from both namespaces, matching
        :meth:`get`'s and ``clear_fields``' blindness. A caller that means
        one side uses :meth:`remove_pfields` or :meth:`remove_mfields`.
        Passing "names only that side has" is not a way to mean one side:
        a pfield name the composer chose can always collide with an mfield
        of the same name, and ``remove_envelope`` did exactly that through
        this method -- removing an envelope on a synth control named
        ``speaker`` reset every same-named loudspeaker override under it
        (docket AUD-140).

        This was the ONE field path in this layer that reached into
        ``tree._rx[node]`` without announcing anything to the tree. Every
        field WRITE goes through ``_write_node_data`` and moves the structure
        version on the way past; a field DELETE moved nothing, so every
        consumer memoized on that version went on serving a value that no
        longer existed. Measured: ``remove_envelope`` left the removed
        envelope's baked amps ``[0.0, 0.25, 0.5, 0.75]`` in place of
        ``[0.1, 0.1, 0.1, 0.1]``, and not only on the inspection surface --
        the effective-parameter-tree snapshot that feeds LOWERING carried
        them too, so the envelope kept sounding after it was removed.

        ``_invalidate_caches`` rather than ``_post_mutation``: deleting an
        override is a data write, and ``_post_mutation`` would additionally
        purge instrument bindings, which a pfield delete has no business
        doing. A write and a delete should be equally visible -- no more
        than that.

        A name another layer owns or derives (see :meth:`reserved_keys`)
        is refused with ValueError and nothing is removed. This method pops
        raw payload keys, and the payload is shared with the rhythm layer:
        ``remove_fields(leaf, ['proportion'])`` used to delete the leaf's
        proportion outright, and ``['metric_duration']`` its derived
        duration, with no error.

        A name beginning with ``'@mf:'`` is refused the same way, on any
        tree, a bare ``ParameterTree`` included: that prefix is how an
        mfield is stored in the payload, not a field name, and every field
        door refuses it. Remove an mfield by its plain name --
        ``['x']``, not ``['@mf:x']``.
        """
        keys = list(keys)
        self._reject_reserved_keys(tree, keys, 'field')
        self._pop_storage_keys(
            tree, node,
            [s for k in keys for s in (k, mfield_storage_key(k))])
        self._announce_removed(tree, node, keys)

    def remove_pfields(self, tree, node, keys):
        """Delete the given PFIELD overrides at *node*; same-named mfields stay.

        The namespace-aware half of :meth:`remove_fields`. A pfield and an
        mfield of the same name are two independent values (see
        :meth:`set_mfields`), so deleting one must not delete the other.
        ``CompositionalUnit.remove_envelope`` deletes through this door: a
        control envelope bakes its values as pfields, and removing it must
        leave a leaf's ``speaker`` or ``group`` routing where the composer
        put it.

        Refused with ValueError, and nothing removed, exactly as
        :meth:`remove_fields` refuses: a name another layer owns or derives
        (:meth:`reserved_keys`), and a name beginning with ``'@mf:'`` --
        that is the storage slot of an mfield, and accepting it here would
        delete the mfield through the pfield door.
        """
        keys = list(keys)
        self._reject_reserved_keys(tree, keys, 'pfield')
        self._pop_storage_keys(tree, node, keys)
        self._announce_removed(tree, node, keys)

    def remove_mfields(self, tree, node, keys):
        """Delete the given MFIELD overrides at *node*; same-named pfields stay.

        Takes plain names (``['group']``, not ``['@mf:group']``) and refuses
        what :meth:`remove_pfields` refuses.
        """
        keys = list(keys)
        self._reject_reserved_keys(tree, keys, 'mfield')
        self._pop_storage_keys(tree, node, [mfield_storage_key(k) for k in keys])

    def _pop_storage_keys(self, tree, node, storage_keys):
        """Pop *storage_keys* from *node*'s payload and announce the delete.

        A delete invalidates what a write invalidates: the effective cache
        and, through ``tree._invalidate_caches()``, the structure version
        every memoized consumer -- lowering included -- is keyed on.
        """
        raw = tree._rx[node]
        if isinstance(raw, dict):
            for k in storage_keys:
                raw.pop(k, None)
        self._effective_cache = None
        tree._invalidate_caches()

    def clear_fields(self, tree, node=None):
        """Remove all overrides and instrument bindings — whole tree, or *node*'s subtree."""
        self._instruments_version = getattr(self, '_instruments_version', 0) + 1
        keys = self.storage_keys()
        if node is None:
            for n in tree.nodes:
                raw = tree._rx[n]
                if isinstance(raw, dict):
                    for k in list(raw.keys()):
                        if k in keys:
                            del raw[k]
            self._node_instruments.clear()
        else:
            targets = [node] + list(tree.descendants(node))
            for n in targets:
                raw = tree._rx[n]
                if isinstance(raw, dict):
                    for k in list(raw.keys()):
                        if k in keys:
                            del raw[k]
                self._node_instruments.pop(n, None)
            self._announce_authored(tree, node, self._pfields)
        self._effective_cache = None


class ParameterApiMixin:
    """Exposes the parameter API on a tree that has a :class:`ParameterLayer`.

    The owning tree must set ``self._param_layer`` to its attached
    ``ParameterLayer`` (done in ``_init_layers``).
    """

    def graft_subtree(self, target_node, subtree, mode='replace'):
        """Graft a subtree (see :meth:`Tree.graft_subtree`), carrying over its
        parameter overrides and instrument bindings.

        In ``'replace'`` mode the target node's own overrides are preserved
        for any key the donor's root does not itself define. Without that,
        ``replace`` wiped them -- the graft writes the donor root's data over
        the target with ``replace=True`` -- while ``subdivide`` and ``'adopt'``
        mode both leave them in place, so the three ways of adding structure
        disagreed about whether a node kept its voicing.

        Living on the mixin rather than on :class:`ParameterTree` is what
        makes it reachable from ``CompositionalTree``, which inherits the
        mixin but not ``ParameterTree`` -- so this ran as
        ``RhythmTree.graft_subtree`` there and silently dropped the donor's
        field registries and instrument bindings.

        The donor's registries and instruments are checked against THIS
        tree's reserved keys before anything moves, and a collision raises
        ValueError with the tree untouched. A bare ``ParameterTree`` may
        legally name a field ``metric_duration`` -- it has no rhythm layer
        -- and copying its registry raw was one more door through which a
        derived key became a field here (ruling R39).
        """
        if not isinstance(subtree, Tree):
            raise TypeError("subtree must be a Tree instance")

        donor_layer = getattr(subtree, '_param_layer', None)
        if donor_layer is not None:
            layer = self._param_layer
            # Instruments first. Binding one registers its pfields, so the
            # donor's registry holds every bound instrument's keys as well;
            # checked second, the registry would raise first and the error
            # could not say which instrument to rename. A kit's members are
            # walked too: the registry never holds a non-default member's
            # keys, so only this loop can see them. Each object once, by
            # identity: one kit bound on every node is one walk.
            distinct = {id(i): i for i in donor_layer._node_instruments.values()}
            for instrument in distinct.values():
                for origin, names in _declared_pfield_groups(instrument):
                    layer._reject_reserved_keys(
                        self, names, 'pfield',
                        origin=f"{origin} in the grafted tree")
            layer._reject_reserved_keys(self, donor_layer._pfields, 'pfield',
                                        origin='the grafted tree')
            layer._reject_reserved_keys(self, donor_layer._mfields, 'mfield',
                                        origin='the grafted tree')

        kept = {}
        if mode == 'replace':
            # STORAGE keys: the payload holds mfields under their encoded
            # slot, so filtering on the plain names would keep none of them.
            owned = self._param_layer.storage_keys()
            donor_root_keys = set(dict(subtree.nodes[subtree.root]))
            kept = {k: v for k, v in dict(self.nodes[target_node]).items()
                    if k in owned and k not in donor_root_keys}

        graft_result = super().graft_subtree(target_node, subtree, mode)

        if donor_layer is not None:
            mapping = {}
            if mode == 'replace':
                mapping = subtree.map_parallel_nodes(
                    self, self_root=subtree.root, other_root=graft_result
                )
            else:
                target_children = list(self.successors(target_node))
                subtree_root_children = list(subtree.successors(subtree.root))
                grafted_children = target_children[-len(subtree_root_children):]
                for o_child, t_child in zip(subtree_root_children, grafted_children):
                    mapping.update(
                        subtree.map_parallel_nodes(
                            self, self_root=o_child, other_root=t_child
                        )
                    )

            self._param_layer._pfields.update(donor_layer._pfields)
            self._param_layer._mfields.update(donor_layer._mfields)

            for old_node, instrument in donor_layer._node_instruments.items():
                mapped = mapping.get(old_node)
                if mapped is not None:
                    self._param_layer._node_instruments[mapped] = copy.deepcopy(instrument)

            self._param_layer._effective_cache = None
            self._own_arrived_pfields(mapping.values())

        if kept:
            # Must go back through the parameter API: on a CompositionalTree
            # the rhythm layer owns the write path and rejects param keys
            # handed to update_node_data.
            pfields = {k: v for k, v in kept.items()
                       if not is_mfield_storage_key(k)}
            # What an envelope wrote on this note is not a write over the
            # figure that replaces it.
            drawn = {k: pfields.pop(k) for k, v in list(pfields.items())
                     if type(v) is EnvelopeValue}
            if drawn:
                self._write_node_data(graft_result, drawn, replace=False)
                self._param_layer._effective_cache = None
            mfields = {mfield_name(k): v for k, v in kept.items()
                       if is_mfield_storage_key(k)}
            if pfields:
                self.set_pfields(graft_result, **pfields)
            if mfields:
                self.set_mfields(graft_result, **mfields)

        return graft_result

    def _own_arrived_pfields(self, nodes):
        """Pfields that arrived with a figure are that figure's own.

        An envelope of the unit they came from means nothing here, so they
        become plain numbers, and they are announced as written.
        """
        layer = self._param_layer
        for node in nodes:
            raw = self._rx[node]
            names = [k for k in raw if k in layer._pfields]
            for k in names:
                raw[k] = plain_value(raw[k])
            if names:
                layer._announce_authored(self, node, names, below=False)

    @property
    def pfields(self):
        """list of str : Registered parameter-field names, sorted."""
        return list(self._param_layer.field_order()[0])

    @property
    def mfields(self):
        """list of str : Registered meta-field names, sorted."""
        return list(self._param_layer.field_order()[1])

    @property
    def pfield_names(self):
        """frozenset of str : Registered parameter-field names (memoized;
        keys are only ever added, so the size keys the cache)."""
        return self._param_layer.pfields_frozen()

    @property
    def mfield_names(self):
        """frozenset of str : Registered meta-field names."""
        return self._param_layer.mfields_frozen()

    @property
    def node_instruments(self):
        """dict : Per-node instrument bindings (node id → Instrument)."""
        return self._param_layer._node_instruments

    def register_pfields(self, keys):
        """Register pfield names without writing any values.

        Guarded like the write doors: registering a name another layer owns
        writes nothing, but it makes that layer's raw node data read back as
        an inherited field on every node -- an events/playback column that
        the parameter layer does not own.
        """
        keys = list(keys)
        self._param_layer._reject_reserved_keys(self, keys, 'pfield')
        self._param_layer._pfields.update(keys)

    def register_mfields(self, keys):
        """Register mfield names without writing any values (see
        :meth:`register_pfields` for why this is guarded)."""
        keys = list(keys)
        self._param_layer._reject_reserved_keys(self, keys, 'mfield')
        self._param_layer._mfields.update(keys)

    def set_pfields(self, node, **kwargs):
        """Set parameter-field overrides at *node* (inherited by its descendants)."""
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")
        self._param_layer.set_pfields(self, node, **kwargs)

    def set_mfields(self, node, **kwargs):
        """Set meta-field overrides at *node* (inherited by its descendants)."""
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")
        self._param_layer.set_mfields(self, node, **kwargs)

    def set_instrument(self, node, instrument):
        """Bind an instrument at *node*; descendants resolve it via ancestor walk."""
        if node not in self:
            raise ValueError(f"Node {node} not found in tree")
        self._param_layer.set_instrument(self, node, instrument)

    def get_instrument(self, node):
        """The instrument governing *node* (None if no ancestor binds one)."""
        return self._param_layer.get_instrument(self, node)

    def get_pfield(self, node, key):
        """Effective pfield value at *node* (None when unset)."""
        return self._param_layer.get_pfield(self, node, key)

    def get_mfield(self, node, key):
        """Effective mfield value at *node* (None when unset)."""
        return self._param_layer.get_mfield(self, node, key)

    def get(self, node, key):
        """Effective value of any key at *node* (``'instrument'`` resolves the instrument)."""
        return self._param_layer.get(self, node, key)

    def items(self, node):
        """dict of all effective field values at *node* (see
        :meth:`ParameterLayer.items` for what a name in both namespaces
        does here)."""
        return self._param_layer.items(self, node)

    def pfield_items(self, node):
        """dict of the effective PFIELD values at *node*."""
        return self._param_layer.pfield_items(self, node)

    def mfield_items(self, node):
        """dict of the effective MFIELD values at *node*."""
        return self._param_layer.mfield_items(self, node)

    def clear_fields(self, node=None):
        """Remove all overrides and instruments — whole tree, or *node*'s subtree."""
        self._param_layer.clear_fields(self, node)

    def remove_fields(self, node, keys):
        """Delete the given override keys at *node*, from BOTH namespaces.

        To delete one side only, use :meth:`remove_pfields` or
        :meth:`remove_mfields`.
        """
        self._param_layer.remove_fields(self, node, keys)

    def remove_pfields(self, node, keys):
        """Delete the given pfield overrides at *node*; same-named mfields stay."""
        self._param_layer.remove_pfields(self, node, keys)

    def remove_mfields(self, node, keys):
        """Delete the given mfield overrides at *node*; same-named pfields stay."""
        self._param_layer.remove_mfields(self, node, keys)

    def _resolve_governing_instrument_node(self, node):
        return self._param_layer._resolve_governing_instrument_node(self, node)


class ParameterTree(ParameterApiMixin, Tree):
    """
    A tree that stores per-node parameter and meta field values.

    Extends ``Tree`` with parameter-field and meta-field semantics: setting a
    value on a node propagates it to all descendants. Overrides are stored
    only at the set site; effective values are cached for O(1) read.

    Parameters
    ----------
    root : int
        The root value used to construct the tree.
    children : tuple
        Subdivision tuple defining the tree structure (same format as
        ``RhythmTree`` subdivisions).
    """
    def __init__(self, root, children: tuple):
        super().__init__(root, children)
        for node in self.nodes:
            raw = self._rx[node]
            if isinstance(raw, dict):
                raw.pop('label', None)
        self._group_dirty = False

    def _init_layers(self):
        self._param_layer = self.attach_layer(ParameterLayer())

    def _after_subtree_built(self, new_tree, node_mapping, renumber):
        src = self._param_layer
        dst = new_tree._param_layer
        dst._pfields = set(src._pfields)
        dst._mfields = set(src._mfields)
        dst._drop_key_memos()
        dst._node_instruments = {}
        for old_node, inst in src._node_instruments.items():
            if old_node in node_mapping:
                dst._node_instruments[node_mapping[old_node]] = inst
        dst._effective_cache = None

    def subtree(self, node, renumber=True):
        """Extract *node*'s subtree as a new ParameterTree (see :meth:`Tree.subtree`)."""
        return super().subtree(node, renumber)

    def __getitem__(self, node):
        return ParameterNode(self, node)

    # On this tree a node's data IS its parameters, so a name that comes in
    # through a node-data door is a field like any other. Unregistered, it
    # stayed out of sight until some other write used the same name. A figure
    # grafted in brings its own registry, and may bring keys that are no
    # parameters, so the doors do it and not the raw write under them.
    def _register_node_data(self, names):
        self._param_layer._pfields.update(
            k for k in names if k != 'label' and not is_mfield_storage_key(k))

    def _register_figure(self, figure):
        """The fields of a plain tree put in, but not what its layers own."""
        if getattr(figure, '_param_layer', None) is not None:
            return
        owned = {k for layer in figure.layers
                 for k in (*layer.owned_keys, *layer.derived_keys)}
        self._register_node_data(
            {k for n in figure.nodes for k in dict(figure.nodes[n])} - owned)

    def graft_subtree(self, target_node, subtree, mode='replace'):
        """See :meth:`ParameterApiMixin.graft_subtree`."""
        result = super().graft_subtree(target_node, subtree, mode)
        self._register_figure(subtree)
        return result

    def add_subtree(self, parent, subtree):
        """Attach a subtree (see :meth:`Tree.add_subtree`)."""
        result = super().add_subtree(parent, subtree)
        self._register_figure(subtree)
        return result

    def add_child(self, parent, **attr):
        """Add a child with these fields (see :meth:`Tree.add_child`)."""
        child = super().add_child(parent, **attr)
        self._register_node_data(attr)
        return child

    def insert_child(self, parent, index, **attr):
        """Insert a child with these fields (see :meth:`Tree.insert_child`)."""
        child = super().insert_child(parent, index, **attr)
        self._register_node_data(attr)
        return child

    def replace_node(self, old_node, **attr):
        """Replace a node's fields (see :meth:`Tree.replace_node`)."""
        result = super().replace_node(old_node, **attr)
        self._register_node_data(attr)
        return result

    def _apply_layer_node_write(self, node, attrs, replace, op):
        super()._apply_layer_node_write(node, attrs, replace, op)
        self._register_node_data(attrs)


class ParameterNode:
    """
    Proxy object for convenient access to a single node's parameter data
    within a ``ParameterTree``.
    
    Returned by ``ParameterTree.__getitem__`` and supports dict-like read/write
    access as well as bulk parameter and meta field operations.
    
    Parameters
    ----------
    tree : ParameterTree
        The owning parameter tree.
    node : int
        The node ID this proxy represents.
    """
    def __init__(self, tree, node):
        self._tree = tree
        self._node = node
        
    def __getitem__(self, key):
        if isinstance(key, str):
            return self._tree.get(self._node, key)
        raise TypeError("Key must be a string")

    def get_instrument(self):
        """The instrument governing this node (None if no ancestor binds one)."""
        return self._tree.get_instrument(self._node)

    def get_pfield(self, key):
        """Effective pfield value at this node (None when unset)."""
        return self._tree.get_pfield(self._node, key)

    def get_mfield(self, key):
        """Effective mfield value at this node (None when unset)."""
        return self._tree.get_mfield(self._node, key)
    
    def __setitem__(self, key, value):
        self._tree.set_pfields(self._node, **{key: value})
    
    def set_pfields(self, **kwargs):
        """
        Set parameter fields on this node and its descendants.
        
        Parameters
        ----------
        **kwargs
            Parameter field names and values.
        """
        self._tree.set_pfields(self._node, **kwargs)
    
    def set_mfields(self, **kwargs):
        """
        Set meta fields on this node and its descendants.
        
        Parameters
        ----------
        **kwargs
            Meta field names and values.
        """
        self._tree.set_mfields(self._node, **kwargs)
        
    def clear(self):
        """Clear all field values from this node and its descendants."""
        self._tree.clear_fields(self._node)
        
    def items(self):
        """
        Get all field values for this node.
        
        Returns
        -------
        dict
            Copy of the node's field data.
        """
        return self._tree.items(self._node)
    
    def active_items(self):
        """
        Get all field values for this node.
        
        Returns
        -------
        dict
            The node's active field data.
        """
        return self._tree.items(self._node)
    
    def copy(self):
        """
        Create a standalone copy of this node's data.
        
        Returns
        -------
        dict
            Dictionary copy of the node's field data.
        """
        return dict(self._tree.items(self._node))
    
    def get(self, key, default=None):
        """
        Get a field value with an optional default.
        
        Parameters
        ----------
        key : str
            The field name.
        default : Any, optional
            Value returned if key is not set.
            
        Returns
        -------
        Any
            The field value, or *default*.
        """
        value = self._tree.get(self._node, key)
        return default if value is None else value
        
    def __dict__(self):
        return self._tree.items(self._node)
        
    def __str__(self):
        return str(self.active_items())
    
    def __repr__(self):
        return repr(self.active_items())
