"""
Compositional units combining temporal structure with parameterized events.

This module provides ``CompositionalUnit``, which extends ``TemporalUnit``
by replacing its rhythm tree with a single **fused** ``CompositionalTree``
carrying rhythm and parameters on one topology -- for hierarchical parameter
management, envelope application, slur marking, and instrument assignment.
The ``Parametron`` class extends ``Chronon`` with parameter field access.

**There is no synchronized ``ParameterTree``, and there never was one to
synchronize** (docket DOC-8). This header used to claim a shadow tree that
the class docstring and :class:`CompositionalTree` both explicitly deny;
the header was simply wrong. The one tree is ``uc._rt``; ``uc.rt`` returns
a *copy* of it and ``uc.pt`` builds an *effective* ``ParameterTree``
snapshot on demand. Neither is stored, and mutating either does not reach
the unit.
"""

from collections.abc import Mapping
from typing import Union, Optional, Any, Literal, NamedTuple
from fractions import Fraction
from dataclasses import dataclass, field
from contextlib import contextmanager, suppress
import copy
import functools
import inspect
import warnings
import weakref
import numpy as _np
import pandas as pd

_PARAMETRON_TEMPORAL_ATTRS = frozenset({
    'start', 'duration', 'end', 'proportion', 'metric_duration',
    'metric_onset', 'node_id', 'is_rest', 'real_onset', 'real_duration'})

from klotho.chronos import TemporalUnit, RhythmTree, Meas
from klotho.chronos.temporal_units.temporal import Chronon, NodeContext, UTNodeHandle, UTNodeSelector
from klotho.chronos.temporal_units.temporal import _UNSET as _UT_UNSET
from klotho.thetos.parameters import ParameterTree
from klotho.thetos.parameters.parameter_tree import (
    EnvelopeValue,
    ParameterApiMixin,
    ParameterLayer,
    RealTimeLayer,
    is_mfield_storage_key,
    mfield_name,
    mfield_storage_key,
)
from klotho.thetos.parameters.bind import Bind
from klotho.thetos.instruments import Instrument
from klotho.thetos.instruments.base import Effect
from klotho.thetos.instruments.base import Kit, _FamilyAccessor
from klotho.dynatos.envelopes import Envelope
from klotho.topos.collections.sequences import Pattern
from klotho.topos.types import Unit


class _BindDraw(NamedTuple):
    """One memoized :class:`Bind` evaluation, stamped with its source Bind.

    ``_bind_memo`` used to hold the drawn value alone, so a draw outlived
    the ``Bind`` that produced it. Every door that REPLACES a Bind had to
    invalidate the memo by hand, and only the public verbs did:
    ``uc.set_pfields`` calls ``_invalidate_bind_memo_subtree``, while the
    raw door ``uc._rt.set_pfields`` reaches the parameter layer directly
    and announces nothing. Measured (LAYER-15): after a raw rebind
    ``uc.events`` served ``0.9664`` and ``uc.copy().events`` served
    ``999.0`` for the same node of the same unit -- two handles disagreeing
    about the music.

    Carrying *bind* makes the memo self-validating: a draw is served only
    while the Bind it came from is still the one the tree holds, so every
    door is closed by construction rather than one override per verb.
    """

    bind: Bind
    value: Any

    def __deepcopy__(self, memo):
        """Share *bind* with the clone; deep-copy only the drawn value.

        ``GraphCore.__deepcopy__`` freshens each node's payload DICT but
        shares the objects inside it, so a deep copy of a unit holds the
        very same ``Bind`` instance its source does. The stamp has to be
        shared the same way, or every deep copy would fail its own identity
        check and silently re-roll every stochastic draw -- measured, that
        was the one regression this class introduced before this method
        existed.
        """
        return _BindDraw(self.bind, copy.deepcopy(self.value, memo))



class CompositionalTree(ParameterApiMixin, RhythmTree):
    """A single tree carrying both a rhythm layer and a parameter layer.

    This fuses what were previously two topologically-mirrored trees (an
    ``RhythmTree`` and a ``ParameterTree``) into one topology, so there is no
    sync to maintain: node ids are shared by construction. Rhythm data
    (``proportion``/``tied`` -> ``metric_duration``/``metric_onset``) is owned by
    the inherited :class:`RhythmLayer`; parameter data (pfields/mfields,
    instruments, inheritance) is owned by an attached :class:`ParameterLayer`
    and exposed through :class:`ParameterApiMixin`. A third layer,
    :class:`RealTimeLayer`, only declares ``real_onset``/``real_duration`` so
    that no field can take those names (ruling R39).
    """

    def _init_layers(self):
        super()._init_layers()
        self._param_layer = self.attach_layer(ParameterLayer())
        # LAST: copies pair old and new layers by position, so appending
        # keeps an older two-layer tree's ParameterLayer paired with ours.
        self.attach_layer(RealTimeLayer())

    def _after_subtree_built(self, new_tree, node_mapping, renumber):
        """Carry the parameter layer onto a subtree extracted from this tree.

        Without this hook ``uc._rt.subtree(node)`` came back rhythm-only:
        the field registries, every per-node override and every instrument
        binding were dropped, and silently. It is the same gap NEW-21 closed
        on the graft path, which fixed only the direction it was scoped to.

        Values are written as **effective** values at every node, matching
        what :class:`ParameterTree` already does -- its subtree copies each
        node's effective dict -- and what the graft path does. The subtree's
        root has lost its ancestors, so anything it inherited from outside
        would otherwise vanish. The governing instrument is carried across
        for the same reason: it is inherited by the same ancestor walk, and
        a subtree that keeps its pfields but loses its instrument does not
        play.

        Writes route through ``set_pfields``/``set_mfields`` rather than
        ``update_node_data``, because on a ``CompositionalTree`` the rhythm
        layer owns the write path and rejects param keys.
        """
        new_tree.register_pfields(self.pfield_names)
        new_tree.register_mfields(self.mfield_names)

        for old_node, new_node in node_mapping.items():
            # The two namespaces are read SEPARATELY. Splitting one merged
            # ``items()`` dict by registry membership is what used to write
            # a name registered on both sides into both.
            pfields = self.pfield_items(old_node)
            mfields = self.mfield_items(old_node)
            if pfields:
                new_tree.set_pfields(new_node, **pfields)
            if mfields:
                new_tree.set_mfields(new_node, **mfields)

        for old_node, instrument in self.node_instruments.items():
            mapped = node_mapping.get(old_node)
            if mapped is not None:
                new_tree.set_instrument(mapped, instrument)

        if new_tree.get_instrument(new_tree.root) is None:
            source_root = next(
                (old for old, new in node_mapping.items() if new == new_tree.root),
                None,
            )
            if source_root is not None:
                governing = self.get_instrument(source_root)
                if governing is not None:
                    new_tree.set_instrument(new_tree.root, governing)

        new_tree._param_layer._effective_cache = None

    def _announce_leaf_surface_change(self, placed=None, heads_before=None):
        """The THIRD id-state event: a leaf that STOPPED BEING A LEAF.

        ``subdivide``/``graft_subtree`` destroy no ids and move none -- the
        edited node keeps its id in place -- but it is interior now, and the
        id-keyed overlays that name it (slur members, control-envelope
        subsets) would inherit their markers onto every note of the subtree
        it grew. The relocation handlers already re-derive leaf-ness from
        the tree, so the event is announced as the identity relocation over
        the (unmoved, undestroyed) survivors.

        The overlays ABSORB it: the new leaves take the ex-leaf's place in
        every span it anchored, which is the single policy for every path
        (Ryan, 2026-08-30 for slurs, 2026-08-31 for control envelopes).
        There used to be an ``_owner_absorbs_leaf_growth`` flag here, set by
        ``UC.subdivide``/``UC.graft_subtree`` to SUPPRESS this seam so their
        own richer heal could absorb instead. That flag existed only because
        the seam dropped while those two verbs absorbed -- one musical
        question answered two ways depending on the handle the caller held.
        With one policy there is nothing left to suppress and the flag is
        gone.

        The marker is read by ``_relocate_id_keyed_state``: only an
        announcement from HERE may rebake a control envelope. The same
        observer is also reached mid-mutation from ``Tree.insert_child``,
        which announces its relocation BEFORE ``_post_mutation`` runs -- at
        that moment the new node has no ``metric_duration`` at all and a
        rebake dies inside ``_compute_timing_cache``. Here, ``super()`` has
        returned and the metric layer is complete.

        ``placed`` is the set of leaves the edit PUT where they now are --
        carried there, or new to the leaf surface -- and ``heads_before``
        maps each tie continuation, as the surface stood BEFORE the edit, to
        its head then. ``None`` (every caller but :meth:`move_subtree`) means
        the edit cannot say. While the announcement runs both are published,
        as ``_leaf_surface_placed`` and ``_leaf_surface_heads_before``, and
        the slur heal reads them so that a note already sounding before the
        edit, outside the arc, which the edit did not carry, can never be
        taken in as growth (SLUR-A2). The identity mapping cannot carry
        that: it names every survivor, so a leaf that was there all along
        and a leaf that just arrived read the same. The pre-edit tie heads
        are what let the heal tell a tie TAIL that was under the arc from
        one that was not, once the edit has re-tied it to another note.
        """
        previous = (getattr(self, '_leaf_surface_placed', None),
                    getattr(self, '_leaf_surface_heads_before', None))
        self._leaf_surface_placed = (
            None if placed is None else frozenset(placed))
        self._leaf_surface_heads_before = (
            None if placed is None else dict(heads_before or {}))
        self._announcing_leaf_surface = True
        try:
            self._notify_nodes_relocated({n: n for n in self.nodes})
        finally:
            self._announcing_leaf_surface = False
            (self._leaf_surface_placed,
             self._leaf_surface_heads_before) = previous

    #: ``callback(node, names, below)``: the owner's ear for pfield writes.
    #: Like the id-state observer, a clone gets none and its owner rebinds.
    _authorship_observer = None

    def _pfields_authored(self, node, names, below):
        """Somebody wrote or cleared pfields *names* at *node* (see
        :meth:`CompositionalUnit._note_authorship`)."""
        if self._authorship_observer is not None:
            self._authorship_observer(node, names, below)

    @contextmanager
    def _instrument_announcements_held(self):
        """Bind several nodes, then announce once.

        ``UC.set_instrument`` and ``UC.set_mfields`` write a whole selection
        and resplit at the end. Without this, the per-node doors below would
        announce inside that loop and split the overlay against a HALF-BOUND selection, once per
        node.
        """
        self._suppress_instrument_announce = getattr(
            self, '_suppress_instrument_announce', 0) + 1
        try:
            yield
        finally:
            self._suppress_instrument_announce -= 1

    def set_mfields(self, node, **kwargs):
        """Write meta fields at *node*, then announce a change of voice.

        ``group`` (the track) and ``speaker`` are half of what an overlay
        takes for "the same instrument", so writing either can cut a slur or
        a control envelope, exactly as :meth:`set_instrument` can. The unit's
        own ``set_mfields`` did that and this door did not: a slur drawn
        across two notes then reached playback spanning two tracks, and the
        second note sounded on the first one's (AUD-51, SLUR-A7).
        """
        result = super().set_mfields(node, **kwargs)
        if 'group' in kwargs or 'speaker' in kwargs:
            self._announce_change_of_voice()
        return result

    def _announce_change_of_voice(self):
        """Announce now, or once at the end of :meth:`batch_writes`."""
        if getattr(self, '_suppress_instrument_announce', 0):
            return
        if self._write_batch_depth:
            self._voice_changed_in_batch = True
        else:
            self._announce_leaf_surface_change()

    _voice_changed_in_batch = False

    @contextmanager
    def batch_writes(self):
        """See :meth:`GraphCore.batch_writes`. A run of changes of voice cuts
        slurs and envelopes once, against the voices as they end up."""
        try:
            with super().batch_writes():
                yield self
        finally:
            if self._voice_changed_in_batch and not self._write_batch_depth:
                self._voice_changed_in_batch = False
                self._announce_leaf_surface_change()

    def set_instrument(self, node, instrument):
        """Bind an instrument at *node*, then announce the surface change.

        An overlay splits at an instrument change (Ryan, 2026-08-31), and
        ``UC.set_instrument`` has always done that eagerly at the end of its
        own write. This door did not, so the two public doors to one operation
        left the unit in two different states -- one descriptor against three
        -- and the split was then attempted LAZILY, from inside
        ``RhythmTree._respell``, where the new nodes have no metric layer yet
        and it died with ``KeyError: 'metric_duration'`` (AF35-3).

        Announcing here is the same seam every structural verb in this class
        already uses: ``super()`` has returned, the metric layer is complete,
        and ``_relocate_id_keyed_state`` reaches one implementation of the
        split rather than two answers to one musical question. Binding moves
        no ids, so the relocation is the identity and every other overlay
        handler is a no-op.
        """
        result = super().set_instrument(node, instrument)
        self._announce_change_of_voice()
        return result

    def subdivide(self, node, S):
        """Subdivide leaf node(s) (see :meth:`RhythmTree.subdivide`),
        announcing the leaf-surface change so overlays drop the
        now-interior node."""
        result = super().subdivide(node, S)
        self._announce_leaf_surface_change()
        return result

    def graft_subtree(self, target_node, subtree, mode='replace'):
        """Graft at a leaf (see :meth:`RhythmTree.graft_subtree`),
        announcing the leaf-surface change so overlays drop the
        now-interior node."""
        result = super().graft_subtree(target_node, subtree, mode)
        self._announce_leaf_surface_change()
        return result

    def insert_child(self, parent, index, **attr):
        """Insert a child (see :meth:`Tree.insert_child`), announcing the
        leaf-surface change when *parent* was a LEAF.

        The third door, and the one that had none. Neither shipped seam
        fires for an insert into a childless leaf: the node is still in the
        tree, so DEATH's ``n not in tree`` test is false, and
        :meth:`Tree.insert_child` announces a relocation only when a sibling
        actually shifted -- an insert into a node with no children shifts
        nothing, so nothing at all was announced. The overlays went on
        naming a node that is interior now, and their markers inherited onto
        every child it grew: measured, three slur heads for one slur, and a
        slur left with a head and no tail.

        The guard used to be ``was_leaf`` alone, on the reasoning that an
        insert under a node that already had children moves siblings and the
        relocation seam reports that. MEASURED FALSE for an APPEND:
        :meth:`Tree.insert_child` announces a relocation only when a sibling
        actually shifts, and appending at ``index == len(children)`` shifts
        nothing. So the second and third of three sequential inserts under
        one node announced NOTHING, and under the absorb policy that left a
        stored slur straddling leaves no seam had ever seen -- a spec
        violating the contiguity ``apply_slur`` enforces, which is the one
        state this whole mechanism exists to prevent. Every insert announces
        now; adding a leaf anywhere changes the leaf surface.

        ``_has_node``, not ``parent in self``: ``__contains__`` is
        re-definable over a different address space by a subclass, and this
        must address nodes by index. The rule is stated on
        :meth:`~klotho.topos.graphs.core.GraphCore._has_node`.
        """
        result = super().insert_child(parent, index, **attr)
        self._announce_leaf_surface_change()
        return result

    def insert(self, index, duration):
        """Insert events into the decomposed surface (see
        :meth:`RhythmTree.insert`), announcing the leaf-surface change.

        ENV-9 part A. The preserved-family verbs rewrite the WHOLE leaf
        surface through ``_respell``, so every real onset moves -- and a
        control envelope's stored values were computed against those onsets.
        ``_respell`` does announce its id relocation, but it announces it
        mid-mutation, before the new nodes have a metric layer, and the
        rebake gate is closed there for exactly that reason: forcing a rebake
        at that moment dies inside ``_compute_timing_cache``. So the envelope
        kept values describing durations that no longer existed.

        Announcing again HERE, after ``super()`` has returned and the metric
        layer is complete, is the same three lines every other door in this
        class carries. Measured before it: a 0->1 ramp over four beats became
        ``[0.1, 0.0, 0.25, 0.5, 0.75]`` -- the inserted leaf with no envelope
        value at all, and the ramp starting after it.

        This was already incoherent with its own neighbour: subdividing a
        leaf the envelope never named rebakes correctly, while ``insert``,
        which moves every onset the envelope depends on, did not.
        """
        result = super().insert(index, duration)
        self._announce_leaf_surface_change()
        return result

    def extract(self, index):
        """Remove events from the decomposed surface (see
        :meth:`RhythmTree.extract`), announcing the leaf-surface change.

        ENV-9 part A, the other half; see :meth:`insert`. Measured before
        this: extracting the first of four beats left the ramp starting at
        ``0.25``, so the envelope never reached its own start.
        """
        result = super().extract(index)
        self._announce_leaf_surface_change()
        return result

    def scale(self, index, ratio):
        """Expand or compress events in place (see :meth:`RhythmTree.scale`),
        announcing the leaf-surface change.

        AUD-9, and the third member of the family :meth:`insert` and
        :meth:`extract` already cover. ``scale`` is the one that hides best,
        because it changes no leaf at all: the SET is identical and only the
        DURATIONS move. So a control envelope kept values it sampled at onsets
        that no longer exist, and nothing raised. Measured before this: a 0->1
        ramp over four equal beats read ``[0.0, 0.25, 0.5, 0.75]`` and still
        read ``[0.0, 0.25, 0.5, 0.75]`` after ``scale(0, 3)`` had made the
        durations ``[2.0, 0.667, 0.667, 0.667]`` -- against ``[0.0, 0.5, 0.667,
        0.833]`` for the same shape built from scratch.

        The announcement alone is not enough, and that is the instructive half:
        ``_queue_envelope_rebakes`` compared the leaf SET and nothing else, so
        with the gate open it still dropped every descriptor. Both halves had
        to change together.
        """
        result = super().scale(index, ratio)
        self._announce_leaf_surface_change()
        return result

    def replace_node(self, old_node, **attr):
        """Replace a node's attributes (see :meth:`Tree.replace_node`),
        announcing a sounding/tie surface change.

        AUD-10, and the last node-data door in this class without an
        announcement. Like :meth:`replace_node_data` it can change the surface
        by OMISSION -- dropping ``tied`` where it was set -- so the surface keys
        are checked on BOTH sides of the write, not only in the incoming payload.

        The lowered consequence is why this is filed above "a slur drawn across
        a rest". Resting node 3 of a slurred ``(1,1,1,1)`` through the sanctioned
        :meth:`make_rest` gives three separate attacks. Doing it through
        ``replace_node`` gave ``new`` at 0.0, ``new`` at 1.0, then ``set`` on
        THAT SAME synth at 3.0 -- one voice held from 1.0 straight across the
        rest and re-addressed after it. The rest was not merely mis-notated; it
        was audibly played.

        This verb used to clear the parameter overrides at the replaced node as
        well, on the reading that this is simply what ``replace=True`` means.
        AF2-3 settled that it is not. ``RhythmLayer.validate_attrs`` REFUSES
        every key but ``proportion``/``tied``, so there is no payload a caller
        could pass that carries a pfield through this door -- and ``replace``
        is only a coherent contract where the caller can supply the full
        replacement. The parameter half is now preserved, which also makes this
        door agree with ``graft_subtree``, where the same question was already
        ruled the same way for the same reason.
        """
        before = set(self[old_node]) if self._has_node(old_node) else set()
        kept = self._param_keys_to_preserve(old_node, set(attr))
        result = super().replace_node(old_node, **attr)
        self._restore_param_keys(old_node, kept)
        self._announce_if_surface_write(set(attr) | before)
        return result

    #: Node-data keys that define the SOUNDING and TIE surface an overlay is
    #: drawn against. A write touching one of these changes what the overlay
    #: means without moving a single id.
    _SURFACE_KEYS = frozenset({'tied', 'proportion'})

    def _announce_if_surface_write(self, keys):
        """Announce only when the write touched the sounding/tie surface.

        Every pfield and mfield write goes through the same node-data
        writers, and ``_bake_envelope`` writes through them in a loop, so
        announcing unconditionally would run the whole overlay heal on the
        hottest path in the library. Announcing on ``tied``/``proportion``
        alone costs one set intersection per write.
        """
        if self._SURFACE_KEYS.intersection(keys):
            self._announce_leaf_surface_change()

    def set_node_data(self, node, **attr):
        """Write node data (see :meth:`Tree.set_node_data`), announcing when
        the write changes the sounding or tie surface.

        ``uc._rt.set_node_data(leaf, tied=True)`` is the ONLY way to author a
        tie in this codebase, and it reproduced TIE-4 byte for byte after
        TIE-4 was closed: tying a slurred note back to its predecessor
        swallows the arc's first member into the tie group, the
        ``_slur_start`` disappears with it, and the arc reaches playback with
        an end marker and no start. ``make_rest`` and ``make_sounding`` were
        wired and this -- the door a composer actually uses -- was not.
        """
        result = super().set_node_data(node, **attr)
        self._announce_if_surface_write(attr)
        return result

    def update_node_data(self, node, attrs: dict):
        """Merge node data (see :meth:`Tree.update_node_data`), announcing a
        sounding/tie surface change. See :meth:`set_node_data`."""
        result = super().update_node_data(node, attrs)
        self._announce_if_surface_write(attrs or {})
        return result

    def set_node_attributes(self, node, attributes):
        """Set node attributes (see :meth:`Tree.set_node_attributes`),
        announcing when the write changes the sounding or tie surface.

        The THIRD instance of AUD-10, found by the gap list AF-2 owed rather
        than by the coverage guard -- and the reason the guard missed it is
        worth keeping. That detector matches a literal ``'tied'``/
        ``'proportion'`` or one of the structural helpers in a method's body.
        This verb's body names none of them; it is a one-line delegation to
        ``_apply_layer_node_write``, exactly as :meth:`set_node_data` and
        :meth:`update_node_data` are. So three siblings on one door were
        overridden and the fourth was invisible, with the guard fully green.
        ``_apply_layer_node_write`` is now in the detector's list.

        Symptoms were byte-identical to ``replace_node``'s: resting a slurred
        leaf left the spec naming it, with no warning, and lowered to one synth
        held from 1.0 straight across the rest and re-addressed at 3.0.
        """
        result = super().set_node_attributes(node, attributes)
        self._announce_if_surface_write(attributes or {})
        return result

    def replace_node_data(self, node, attrs: dict):
        """Replace node data (see :meth:`Tree.replace_node_data`), announcing
        a sounding/tie surface change.

        A REPLACE can change the surface by OMISSION -- dropping ``tied``
        where it used to be set -- so this announces whenever the surface
        keys appear on either side of the write, not only in the incoming
        dict.

        Like :meth:`replace_node`, this preserves the node's parameter data
        (AF2-3). At the ROOT the destroyed key was ``group`` -- track and
        loudspeaker routing, which the constructor sets on every unit -- so a
        root replace silently unrouted the whole unit.
        """
        before = set(self[node]) if self._has_node(node) else set()
        kept = self._param_keys_to_preserve(node, set(attrs or {}))
        result = super().replace_node_data(node, attrs)
        self._restore_param_keys(node, kept)
        self._announce_if_surface_write(set(attrs or {}) | before)
        return result

    def _param_keys_to_preserve(self, node, incoming):
        """Capture the parameter-layer payload a ``replace`` would drop.

        The key set is ``ParameterLayer.storage_keys()`` -- pfield names
        verbatim plus the encoded ``@mf:`` mfield slots -- intersected with the
        node's current payload, minus whatever the caller is writing, and minus
        the keys another layer owns or derives.

        It is deliberately NOT "the keys this write path would refuse", which
        is a strictly larger set and a trap: that set also contains
        ``metric_duration``/``metric_onset``, which the rhythm layer RECOMPUTES
        inside ``super()``. Restoring those overwrites the freshly computed
        values with stale pre-edit ones that nothing recomputes again, so the
        bar stops summing to its own span -- silently, with the parameter half
        working and the full suite green.

        The ``reserved_keys`` subtraction keeps that true whatever the
        registry holds. Every registration door now refuses a reserved name
        (ruling R39; ``ParameterLayer.set_instrument`` was the last door to
        gain the check, ``LAYER-22``), so a tree built by this code never
        registers one. A registry can still carry one from before that check
        -- a tree unpickled from an older version, for example, keeps the
        registry it was saved with -- and without the subtraction this helper
        would then restore stale rhythm, reintroducing the exact defect the
        paragraph above rejects. Measured while that door was open: a 4/4
        bar's durations summed to 5/8.
        """
        if not self._has_node(node):
            return {}
        layer = self._param_layer
        owned = layer.storage_keys() - layer.reserved_keys(self)
        return {k: v for k, v in dict(self[node]).items()
                if k in owned and k not in incoming}

    def _restore_param_keys(self, node, kept):
        """Write the captured values back, as THE SAME OBJECTS.

        Same objects, never copies: a stored :class:`Bind` must come back
        itself, not a re-draw of itself, or R33 is violated by the repair.

        The cache is dropped by hand because ``_write_node_data`` invalidates
        nothing and ``ParameterLayer._build_effective`` returns early on a warm
        cache.

        MUST be called between ``super()`` and ``_announce_if_surface_write``.
        After the announce, a ``control=True`` respell has already run and this
        write puts the edited node's pre-edit value back over its respelled
        one -- a kink in a curve nobody drew. The window is one line wide.
        """
        if not kept:
            return
        self._write_node_data(node, kept, replace=False)
        self._param_layer._effective_cache = None

    def make_rest(self, node):
        """Rest a node and its subtree (see :meth:`RhythmTree.make_rest`),
        announcing the change to the TIE and REST surface.

        A FOURTH kind of event, and the first one that moves no id and kills
        no node. The leaf surface is untouched -- every leaf is still a leaf
        -- but two things an overlay is defined against did change: a leaf
        that was sounding is now silent, and ``make_rest`` clears ``tied``
        on the way down (a tied rest is illegal, charter §1), so a leaf that
        was a tie CONTINUATION has stopped being one.

        Neither was announced, and the consequence was TIE-3. ``apply_slur``
        snaps a selection onto tie-group heads, so a continuation sits in an
        arc's SPAN but never in its member set; ``_split_slurs_for_rests``
        guards on ``leaf_set.intersection(nodes_to_rest)``, which a
        continuation cannot satisfy. Measured on a four-beat unit with leaf
        3 tied to leaf 2 and a slur over 2..4: resting leaf 3 left the arc
        stored as ``(2, 4)`` with a rest at 3 sitting inside its span, drawn
        across that rest all the way to the lowering, and warned nothing.

        The heal needed no new rule. ``_remap_slur_specs`` re-derives
        leaf-ness, tie groups and rests from the tree, and
        ``_contiguous_slur_segments`` already refuses a gap leaf that is not
        a continuation of the member before it -- asked about the defective
        state above it returns ``[]``, correctly, because two one-note runs
        are not a slur. What was missing was only that anyone asked it.
        """
        result = super().make_rest(node)
        self._announce_leaf_surface_change()
        return result

    def make_sounding(self, node):
        """Un-rest a node and its subtree (see
        :meth:`RhythmTree.make_sounding`), announcing the change to the TIE
        and REST surface.

        The other half of the fourth event, and the direction that is easy
        to miss: un-resting a leaf can make the leaf AFTER it a tie
        continuation, because that leaf's ``tied`` flag was inert only while
        its predecessor was silent. TIE-4 is what follows when the newly
        swallowed leaf is an arc's FIRST member -- it stops producing an
        event at all, the ``_slur_start`` sitting on ``leaf_nodes[0]``
        vanishes with it, and ``_sc_assembly`` takes the not-a-start branch
        for every event of the arc. Measured: one ``_slur_end`` and no
        ``_slur_start`` anywhere, an arc reaching playback that no note
        opens.

        Again the rule already existed. Charter §8 makes tie groups atomic
        for slur membership and snaps a selection to the head; applying that
        same rule after the fact re-heads the arc onto the leaf that now
        carries the attack, and ``_contiguous_slur_segments`` accepts the
        result because the swallowed member is a legal gap -- it is a
        continuation of the member immediately before it.
        """
        result = super().make_sounding(node)
        self._announce_leaf_surface_change()
        return result

    def add_child(self, parent, **attr):
        """Add a child (see :meth:`Tree.add_child`), announcing the
        leaf-surface change.

        The FOURTH door, found 2026-08-31 while auditing why this class
        carries seven hand-written copies of the same three lines. Nothing
        announced here: ``add_child`` appends, so :meth:`Tree.insert_child`'s
        relocation announcement -- which fires only when a sibling actually
        shifts -- never ran, and there was no override to announce the
        leaf-surface change either. Measured on a two-note slur: three
        ``add_child`` calls on a member produced a spec still naming the now
        interior node and **three slur heads for one slur** on the lowering
        surface, byte-identical to the corruption ``LAYER-12`` was written to
        close. It reached the freed-id hazard too: the stale member survives
        until the id is reused.
        """
        result = super().add_child(parent, **attr)
        self._announce_leaf_surface_change()
        return result

    def add_subtree(self, parent, subtree, **kwargs):
        """Attach a subtree (see :meth:`Tree.add_subtree`), announcing the
        leaf-surface change.

        The FIFTH door, and the same omission: measured, a slurred leaf that
        gained a subtree kept its stale spec and showed TWO slur heads.
        """
        before = set(self.nodes)
        result = super().add_subtree(parent, subtree, **kwargs)
        self._own_arrived_pfields([n for n in self.nodes if n not in before])
        self._announce_leaf_surface_change()
        return result

    def move_subtree(self, node, new_parent):
        """Re-parent a subtree (see :meth:`Tree.move_subtree`), announcing
        the leaf-surface change.

        ``new_parent`` may have been a leaf a moment ago; it is interior
        now. That is the same THIRD event ``subdivide`` and
        ``graft_subtree`` announce, and it was the one member of the class
        left unwired -- so a slur's end marker landed on the note that
        moved IN, which was never in the slur.

        It is also the one verb that REORDERS leaves that already existed,
        so it is the one verb that can leave a note the composer did not
        slur sitting between notes they did. The announcement therefore
        names what the move placed: the leaves it carried, plus any leaf
        new to the surface (an old parent left childless). Every other leaf
        was there before and was not moved, so the heal must not read it as
        growth (SLUR-A2). It also names the tie heads as they stood before
        the move, because a move re-ties: a tail left behind belongs to
        whatever note now precedes it."""
        before = set(self.leaf_nodes)
        heads_before = {continuation: group[0]
                        for group in self.tie_groups
                        for continuation in group[1:]}
        result = super().move_subtree(node, new_parent)
        placed = set(self.subtree_leaves(node))
        placed.update(n for n in self.leaf_nodes if n not in before)
        self._announce_leaf_surface_change(placed=placed,
                                           heads_before=heads_before)
        return result

    # DEATH through a verb reached on the raw tree. ``_announce_leaf_surface_change``
    # publishes the identity relocation over the SURVIVORS, and
    # ``_notify_nodes_relocated`` reads absence from that mapping as destroyed --
    # so the one seam serves both events and no third mechanism is introduced.
    # These overrides exist for the raw ``uc._rt.*`` path, which nothing
    # intercepted. (An earlier comment here said the unit's own deleters
    # suppressed the seam via ``_owner_absorbs_leaf_growth``; they never set
    # that flag -- only ``UC.subdivide`` and ``UC.graft_subtree`` did -- and
    # the flag no longer exists.)
    #
    # A call that would strip the root bare is refused inside ``super()``
    # (``RhythmTree._refuse_stripping_the_root``, RT-26 / ruling ON-6) before
    # anything is removed, so it raises with nothing to announce.

    def prune(self, node):
        """Prune a leaf (see :meth:`Tree.prune`), announcing the death so
        no overlay keeps naming the freed id."""
        result = super().prune(node)
        self._announce_leaf_surface_change()
        return result

    def remove_subtree(self, node):
        """Remove a subtree (see :meth:`Tree.remove_subtree`), announcing
        the death so no overlay keeps naming a freed id."""
        result = super().remove_subtree(node)
        self._announce_leaf_surface_change()
        return result

    def prune_leaves(self, n):
        """Prune leaves (see :meth:`Tree.prune_leaves`), announcing the
        deaths so no overlay keeps naming a freed id."""
        result = super().prune_leaves(n)
        self._announce_leaf_surface_change()
        return result

    def prune_to_depth(self, max_depth):
        """Truncate below a depth (see :meth:`Tree.prune_to_depth`),
        announcing the deaths so no overlay keeps naming a freed id."""
        result = super().prune_to_depth(max_depth)
        self._announce_leaf_surface_change()
        return result


@dataclass(frozen=True)
class ParentDistributionView:
    """Read-only view of a parent node during pfield/mfield distribution.

    Carries the parent's structural handle (``ref``), rest status, current
    effective ``pfields``/``mfields``, and resolved ``instrument``.
    Selection fields (``index``/``total``) are intentionally absent —
    parents are not part of the current distribution selection. ``parent``
    chains upward lazily, so ``ctx.parent.parent.depth`` is valid up to the
    root. Unknown attributes forward to the handle -- the same structural,
    timing and navigation set as :class:`NodeContext`, minus
    ``index``/``total``. ``dir()`` lists them.
    """

    ref: UTNodeHandle
    is_rest: bool
    pfields: dict
    mfields: dict
    instrument: Any
    _owner: Any = field(repr=False, compare=False)

    @property
    def id(self) -> int:
        """int : The raw integer node id."""
        return self.ref.id

    @property
    def parent(self) -> Optional['ParentDistributionView']:
        """ParentDistributionView or None : Lazy view of the next parent up (None at the root)."""
        return self._owner._build_parent_distribution_view(self.id)

    def __getattr__(self, key):
        return getattr(self.ref, key)

    def __dir__(self):
        # __getattr__ forwards to the handle, so the forwarded names --
        # depth, path, sibling_index, sibling_total, proportion,
        # real_onset, leaves, children ... -- are invisible to plain dir()
        # and to tab completion. That invisibility is how an audit once
        # concluded they were missing. Advertise them.
        return sorted(set(object.__dir__(self)) | set(dir(self.ref)))


@dataclass(frozen=True)
class DistributionContext(NodeContext):
    """Per-node context handed to callables during pfield/mfield distribution.

    Extends :class:`NodeContext` (``index``/``total`` within the selection,
    plus every forwarded handle attribute -- ``depth``, ``path``,
    ``sibling_index``, ``sibling_total``, ``proportion``, ``real_onset``,
    ``real_duration``, ``leaves``, ``children`` ...) with the node's rest
    status, current
    effective ``pfields``/``mfields``, and resolved ``instrument``.
    ``ctx.parent`` returns a :class:`ParentDistributionView`.
    """

    is_rest: bool
    pfields: dict
    mfields: dict
    instrument: Any
    _owner: Any = field(repr=False, compare=False)

    @property
    def parent(self) -> Optional[ParentDistributionView]:
        """ParentDistributionView or None : View of the parent node (None at the root)."""
        return self._owner._build_parent_distribution_view(self.id)


PFieldContext = DistributionContext

# Meta-field names the playback engine consumes (poly-voice strum spread and
# track/group routing). The unified ``set()`` routes bare kwargs with these
# names to mfields; everything else goes to pfields.
#
# An mfield is not a pfield but has an effect on one or more pfields.
# ``group`` declares no synth control at all, and its whole effect is to
# set ``out``: it picks WHICH BUS the voice writes to. ``speaker`` does the
# same thing at finer grain -- ``group`` picks the bus, ``speaker`` picks
# the lane within it, and the engine adds the two together. Neither is
# ever passed to a synth as a control.
#
# Membership here also buys ``speaker`` the rule multichannel v1 needs:
# engine mfields cannot be changed on a live node (``Event.add_set``), so
# a source cannot walk across loudspeakers during a held note.
ENGINE_MFIELDS = frozenset({'strum', 'group', 'speaker'})

# The structural columns of ``CompositionalUnit.events``, in table order:
# the unit's own facts about each event, written before the pfield/mfield
# dicts are merged on top. They are the guaranteed contract, so the merge
# must never overwrite one -- see ``CompositionalUnit.events``. Kept beside
# ENGINE_MFIELDS rather than inside the property so a test can assert the
# two lists have not drifted apart.
_UC_EVENT_COLUMNS = ('node_id', 'start', 'dur', 'metric_dur', 'instrument')


def _leaf_ordinal(pt, node):
    """Position of *node* among the tree's leaves (0 for non-leaves).

    The rotation ordinal for family round-robin: keyed on tree position
    rather than call order, so resolving the same leaf any number of
    times (display, IR build, per-voice lowering) picks the same member
    and replays are identical.
    """
    try:
        return pt.leaf_index_map.get(node, 0)
    except AttributeError:
        return 0


def _concretize_family_selector(kit, selector_val, pt, node):
    """Map family names in a selector value to concrete member keys.

    Scalars rotate by the leaf's position among the tree's leaves; tuple
    elements offset that ordinal by their position, so simultaneous
    voices drawing from one pool get different variants. Non-family
    values pass through unchanged (``is``-identity preserved).
    """
    if isinstance(selector_val, str) and selector_val in kit._families:
        return kit._family_member_key_at(selector_val, _leaf_ordinal(pt, node))
    if isinstance(selector_val, tuple) and selector_val:
        base = None
        out = list(selector_val)
        changed = False
        for i, el in enumerate(selector_val):
            if isinstance(el, str) and el in kit._families:
                if base is None:
                    base = _leaf_ordinal(pt, node)
                out[i] = kit._family_member_key_at(el, base + i)
                changed = True
        return tuple(out) if changed else selector_val
    return selector_val


def _merge_kit_member_defaults(kit, selector_tuple):
    """Element-wise merge of member default pfields for a tuple selector.

    Each element of *selector_tuple* resolves to a Kit member; for every
    default pfield key across those members, the merged dict carries a
    scalar when all members agree and a tuple aligned with the selector
    tuple otherwise (so each expanded voice gets its own member's
    defaults, e.g. per-voice ``buf`` for sampler kits).
    """
    members = [kit._resolve(k, advance=False) for k in selector_tuple]
    dicts = [dict(m.pfields) if hasattr(m, 'pfields') else {} for m in members]
    keys = []
    for d in dicts:
        for k in d:
            if k not in keys:
                keys.append(k)
    merged = {}
    for k in keys:
        values = [d.get(k) for d in dicts]
        present = [v for v in values if v is not None]
        if not present:
            continue
        first = present[0]
        if all(v == first for v in present):
            merged[k] = first
        else:
            merged[k] = tuple(v if v is not None else first for v in values)
    return merged


def _resolve_kit_member(inst, pt, node):
    if isinstance(inst, Kit):
        selector_val = pt.get_pfield(node, inst.selector)
        selector_val = _concretize_family_selector(inst, selector_val, pt, node)
        if isinstance(selector_val, tuple) and selector_val:
            from types import SimpleNamespace
            return SimpleNamespace(
                pfields=_merge_kit_member_defaults(inst, selector_val)
            )
        # Compose-time introspection: never step the loose-Event rotation
        # counters (families were concretized above anyway).
        return inst._resolve(selector_val, advance=False)
    return inst


def _build_pfield_context(uc, node: int, index: int, total: int, is_rest: bool) -> DistributionContext:
    _ = is_rest
    return uc._build_node_context(node, index, total)


# --- Which distributed callables receive the DistributionContext -----------
#
# One rule, one memoized helper, three call sites (Bind resolution,
# ``_distribute_to_targets`` and the callable branch of ``set_instrument``).
# Provisional ruling ON-3 (docket AF3-7, awaiting Ryan):
#
#   A callable receives the context if and only if it has a positional
#   parameter WITHOUT a default, or a ``*args`` parameter and no defaulted
#   positional. Keyword-only parameters and ``**kwargs`` never count; a
#   callable whose signature cannot be inspected is called with no arguments.
#
# That is Python's own meaning of a default: a defaulted parameter is filled
# only when the caller has something for it. So the loop-capture idiom
# ``lambda ch=ch: ...`` is called with no arguments and keeps ``ch``, the
# corpus spelling ``lambda c, ch=ch: ...`` receives the context in ``c``, and
# bound methods such as ``ens.pick`` (``family=None``) and
# ``ens.drums.pick`` (``*, rng=None``) are zero-argument draws. The rule this
# replaced counted defaulted positional SLOTS, so ``ctx`` landed in ``ch``.
#
# Three diagnostics come with it: a teaching TypeError before any call when
# the chosen call cannot bind (or the shape is ambiguous); a note on a
# TypeError/AttributeError the callable itself raises; and one UserWarning
# per callable for the old ``lambda c=None:`` spelling, which now receives
# nothing -- whether it is a function, a bound method, a functools.partial,
# a class or a callable object.

_CONTEXT_CALL_MEMO = weakref.WeakKeyDictionary()
# Bound methods are new objects on every attribute access, so they are
# memoized on their underlying function (every binding of one function has
# the same bound signature). A separate table keeps an unbound function
# passed directly from sharing an entry with its bound form.
_BOUND_CONTEXT_CALL_MEMO = weakref.WeakKeyDictionary()
# A callable that cannot key a dict (a dataclass instance with __call__ has
# __hash__ = None) is memoized on its identity: id(fn) -> (weakref, plan).
# The weakref's callback drops the entry when fn is collected, so a reused
# id never reads another callable's plan.
_IDENTITY_CONTEXT_CALL_MEMO = {}
# A callable that cannot be weakly referenced (an object of a class with
# __slots__ and no __weakref__) is planned again on every call, because
# keeping its plan would pin it. Its warning is remembered here by its text,
# which names the definition site, so the warning is still given once.
_WARNED_UNKEPT_PLANS = set()

_SPELLINGS = (
    "To receive the context, give the callable one positional parameter "
    "without a default: lambda c, ch=ch: ... ; to receive nothing, give "
    "every parameter a default: lambda ch=ch: ..."
)


class _ContextCall:
    """How Klotho calls one distributed callable. See the rule above."""

    __slots__ = ('passes_context', 'refusal', 'warning', 'reason',
                 'display', 'warned', 'klotho_owned', 'kept')

    def __init__(self, passes_context, reason, display,
                 refusal=None, warning=None):
        self.passes_context = passes_context
        self.reason = reason
        self.display = display
        self.refusal = refusal
        self.warning = warning
        self.warned = False
        # False when no memo holds this plan (see _unkept_plan): `warned`
        # then dies with it, so the warning is remembered by its text.
        self.kept = True
        # True when the call fills a Python function defined in Klotho
        # (Bind.index's and Bind.mfield's wrapper lambdas, ens.pick): that
        # signature is Klotho's own API, so neither the None-default warning
        # nor the note on an inner error applies to it.
        self.klotho_owned = False


def _python_function_behind(fn):
    """The Python function whose parameters a call to *fn* fills, or None.

    Follows a ``functools.partial`` to its ``func``, a bound method to its
    ``__func__``, a class to its metaclass's Python ``__call__`` or else the
    ``__init__`` (else ``__new__``) it defines in Python, and a callable
    object to its class's ``__call__``. None means the call runs compiled
    code (a numpy method, a builtin).
    """
    for _ in range(32):  # partials can nest; bound the walk regardless
        if isinstance(fn, functools.partial):
            fn = fn.func
        elif inspect.ismethod(fn):
            fn = fn.__func__
        elif inspect.isfunction(fn):
            return fn
        elif isinstance(fn, type):
            meta_call = getattr(type(fn), '__call__', None)
            if inspect.isfunction(meta_call):
                return meta_call
            for name in ('__init__', '__new__'):
                member = getattr(fn, name, None)
                if inspect.isfunction(member):
                    return member
            return None
        else:
            call = getattr(type(fn), '__call__', None)
            if not (inspect.isfunction(call) or inspect.ismethod(call)
                    or isinstance(call, functools.partial)):
                return None
            fn = call
    return None


def _callable_name(fn):
    if isinstance(fn, functools.partial):
        return f"functools.partial({_callable_name(fn.func)})"
    name = getattr(fn, '__qualname__', None) or getattr(fn, '__name__', None)
    if isinstance(name, str):
        return name
    return f"{type(fn).__qualname__} object"


def _callable_display(fn):
    """Name a callable for a message: qualname, plus where it was defined."""
    name = _callable_name(fn)
    code = getattr(_python_function_behind(fn), '__code__', None)
    if code is not None:
        return f"{name} (defined at {code.co_filename}:{code.co_firstlineno})"
    return name


def _is_klotho_module(module):
    return isinstance(module, str) and (module == 'klotho'
                                        or module.startswith('klotho.'))


def _plan_context_call(fn):
    target = _python_function_behind(fn)
    klotho_owned = target is not None and _is_klotho_module(
        getattr(target, '__module__', None))
    plan = _plan_context_call_shape(fn, target, klotho_owned)
    plan.klotho_owned = klotho_owned
    return plan


def _plan_context_call_shape(fn, target, klotho_owned):
    display = _callable_display(fn)
    try:
        sig = inspect.signature(fn)
    except (ValueError, TypeError):
        return _ContextCall(False, "its signature cannot be inspected",
                            display)
    P = inspect.Parameter
    params = list(sig.parameters.values())
    positional = [p for p in params
                  if p.kind in (P.POSITIONAL_ONLY, P.POSITIONAL_OR_KEYWORD)]
    required = [p.name for p in positional if p.default is P.empty]
    defaulted = [p for p in positional if p.default is not P.empty]
    var_positional = next((p.name for p in params
                           if p.kind is P.VAR_POSITIONAL), None)

    if required:
        plan = _ContextCall(
            True, f"its parameter {required[0]!r} has no default", display)
    elif var_positional is not None and defaulted:
        names = ', '.join(repr(p.name) for p in defaulted)
        return _ContextCall(
            False, "its shape is ambiguous", display,
            refusal=(
                f"{display}: signature {sig} is ambiguous as a distributed "
                f"value. Every named positional parameter has a default "
                f"({names}), but it also takes *{var_positional}, so Klotho "
                f"cannot tell whether it wants the node's "
                f"DistributionContext. {_SPELLINGS} (without "
                f"*{var_positional})."
            ),
        )
    elif var_positional is not None:
        plan = _ContextCall(
            True, f"it takes *{var_positional} and has no defaulted "
                  f"positional parameter", display)
    else:
        if defaulted:
            names = ', '.join(repr(p.name) for p in defaulted)
            reason = (f"every positional parameter has a default ({names}), "
                      f"and a defaulted parameter is filled only when the "
                      f"caller has something for it")
        else:
            reason = "it takes no positional parameter"
        plan = _ContextCall(False, reason, display)

    try:
        if plan.passes_context:
            sig.bind(None)
        else:
            sig.bind()
    except TypeError as exc:
        call = ("fn(ctx), with the node's DistributionContext as its one "
                "positional argument" if plan.passes_context
                else "fn(), with no arguments")
        plan.refusal = (
            f"{display}: signature {sig} cannot be used as a distributed "
            f"value. Klotho calls it once per target node as {call}, because "
            f"{plan.reason}, and that call cannot bind ({exc}). A "
            f"distributed callable takes the DistributionContext as its one "
            f"positional parameter without a default (read ctx.index, "
            f"ctx.total, ctx.pfields ...), or takes no arguments. "
            f"{_SPELLINGS}"
        )
        return plan

    if not plan.passes_context:
        # The old spelling for "give me the context" was lambda c=None: ...;
        # under this rule it receives nothing and takes its None branch.
        # Flagged whenever the call fills a Python function written outside
        # Klotho -- a function or lambda, or one reached through a bound
        # method, a functools.partial, a class or a callable object. A
        # compiled library method's None default (numpy's
        # ``rng.random(size=None)``) and Klotho's own documented zero-arg
        # methods (``ens.pick(family=None)``) are their own API, not a
        # request for the context.
        none_defaulted = [p.name for p in defaulted if p.default is None]
        if none_defaulted and target is not None and not klotho_owned:
            names = ', '.join(repr(n) for n in none_defaulted)
            plan.warning = (
                f"{display} is called with no arguments, so its parameter(s) "
                f"{names} keep the default None: it does not receive the "
                f"node's DistributionContext, because {plan.reason}. If it "
                f"was written to receive the context, drop the default. "
                f"{_SPELLINGS}"
            )
    return plan


def _context_call_plan_unchecked(fn):
    # inspect.signature costs 13-102us per call and target loops used to
    # re-derive it per node; memoize weakly, so user lambdas are not pinned.
    if inspect.ismethod(fn):
        memo, key = _BOUND_CONTEXT_CALL_MEMO, fn.__func__
    else:
        memo, key = _CONTEXT_CALL_MEMO, fn
    try:
        return memo[key]
    except KeyError:
        pass
    except TypeError:
        # Unhashable, or not weakly referenceable (a builtin).
        if memo is _CONTEXT_CALL_MEMO:
            return _context_call_plan_by_identity(fn)
        return _unkept_plan(fn)
    plan = _plan_context_call(fn)
    try:
        memo[key] = plan
    except TypeError:
        pass
    return plan


def _context_call_plan_by_identity(fn):
    key = id(fn)
    entry = _IDENTITY_CONTEXT_CALL_MEMO.get(key)
    if entry is not None and entry[0]() is fn:
        return entry[1]
    try:
        ref = weakref.ref(fn, lambda _r, key=key, memo=_IDENTITY_CONTEXT_CALL_MEMO:
                          memo.pop(key, None))
    except TypeError:
        return _unkept_plan(fn)
    plan = _plan_context_call(fn)
    _IDENTITY_CONTEXT_CALL_MEMO[key] = (ref, plan)
    return plan


def _unkept_plan(fn):
    """Plan *fn*, which cannot be weakly referenced, without keeping the plan.

    Keeping it would pin *fn*, so it is planned again on the next call. Its
    warning counts as given if one with the same text was (the text names
    the definition site): two such objects of one class warn once.
    """
    plan = _plan_context_call(fn)
    plan.kept = False
    plan.warned = plan.warning in _WARNED_UNKEPT_PLANS
    return plan


def _klotho_caller_stacklevel():
    """``stacklevel`` that points a warning at the first frame outside Klotho.

    ``contextlib`` stands between two Klotho frames whenever a warning is given
    as a ``with`` block closes. Left in, it was named as the place, and Python,
    which shows a warning once for each place, then showed it once for all.
    """
    import sys
    level = 1
    frame = sys._getframe(1)
    while frame is not None and (
            frame.f_globals.get('__name__') == 'contextlib'
            or _is_klotho_module(frame.f_globals.get('__name__'))):
        frame = frame.f_back
        level += 1
    return level


def _context_call_plan(fn):
    """Decide, once per callable, how Klotho calls *fn* during distribution.

    Raises the teaching TypeError before any call when the chosen call
    cannot bind or the shape is ambiguous, and emits the one-time
    ``lambda c=None:`` UserWarning.
    """
    plan = _context_call_plan_unchecked(fn)
    if plan.refusal is not None:
        exc = TypeError(plan.refusal)
        exc._klotho_context_noted = True
        raise exc
    if plan.warning is not None and not plan.warned:
        warnings.warn(plan.warning, UserWarning,
                      stacklevel=_klotho_caller_stacklevel())
        # Marked only once warn() returns: a warnings-as-errors filter
        # raises here, and that callable must raise again on its next use
        # rather than proceed silently with its None branch.
        plan.warned = True
        if not plan.kept:
            _WARNED_UNKEPT_PLANS.add(plan.warning)
    return plan


def _call_distributed(fn, plan, ctx):
    """Call *fn* the way *plan* says; annotate a TypeError/AttributeError it raises.

    No note when *fn* is Klotho's own (``plan.klotho_owned``): the error
    then comes from what that function calls -- Bind.index's ``map(i, n)``,
    for one -- and the advice about *fn*'s parameters would point the wrong
    way. Either way the exception is marked, so a distributed callable
    further out does not annotate it with its own, unrelated call.
    """
    try:
        return fn(ctx) if plan.passes_context else fn()
    except (TypeError, AttributeError) as exc:
        if not getattr(exc, '_klotho_context_noted', False):
            try:
                if not plan.klotho_owned:
                    call = ("with the node's DistributionContext as its one "
                            "positional argument" if plan.passes_context
                            else "with no arguments")
                    exc.add_note(
                        f"Klotho called {plan.display} {call}, because "
                        f"{plan.reason}. {_SPELLINGS}"
                    )
                exc._klotho_context_noted = True
            except AttributeError:
                pass
        raise


def _callable_arity(fn):
    """1 when Klotho passes *fn* the DistributionContext, else 0.

    A report on :func:`_context_call_plan`'s rule that never raises or
    warns; the call sites use the plan itself.
    """
    return 1 if _context_call_plan_unchecked(fn).passes_context else 0


def _instrument_shape_error(instrument):
    """Message naming every shape ``set_instrument`` accepts.

    Shared by CompositionalUnit.set_instrument (which rejects the argument
    itself) and ParameterLayer.set_instrument (which rejects whatever a
    callable RETURNED), so both report the same accept-list.
    """
    return (
        f"set_instrument got {type(instrument).__name__!r}, which is not a "
        f"usable instrument: {instrument!r}. Accepted: an Instrument or "
        f"Effect instance, a SynthDef name (str), a "
        f"Pattern, or a callable returning one of those (called once per "
        f"node, with the node's DistributionContext or with no arguments). "
        f"(An Ensemble or its family list is not itself an instrument: write "
        f"ens.drums.pick, or index a member.)"
    )


def _reject_fx_as_instrument(def_name):
    """Raise if *def_name* names a known effect or infra SynthDef.

    Voice assignment (``set_instrument``) is for instrument defs only;
    effects belong in a track's insert chain. No-ops for non-strings and
    names of unknown kind (treated as instruments).
    """
    if not isinstance(def_name, str) or not def_name:
        return
    global _ss_synth_kind
    if _ss_synth_kind is None:
        from klotho.thetos.instruments._shared import ss_synth_kind
        _ss_synth_kind = ss_synth_kind
    kind = _ss_synth_kind(def_name)
    if kind == 'fx':
        raise TypeError(
            f"'{def_name}' is an effect SynthDef, not an instrument. Use "
            f"SynthDefFX('{def_name}', ...) in Score.track(inserts=[...]) "
            f"or Ensemble.set_inserts(...) instead of set_instrument."
        )
    if kind == 'infra':
        raise TypeError(
            f"'{def_name}' is an internal engine SynthDef and cannot be "
            f"used as an instrument."
        )


# Lazy singletons for per-call imports in the setter hot paths (the
# imports themselves are cheap dict hits, but 4 of them per coerced value
# added up to 71us per 4-tuple in the audit profile).
_ss_synth_kind = None
_PITCH_TYPES = None


def _pitch_types():
    global _PITCH_TYPES
    if _PITCH_TYPES is None:
        from klotho.tonos import Pitch
        from klotho.tonos.chords.chord import Chord, Voicing
        from klotho.tonos.pitch.pitch_collections import PitchCollectionBase
        _PITCH_TYPES = (Pitch, Chord, Voicing, PitchCollectionBase)
    return _PITCH_TYPES


def _is_per_note(value):
    """Whether *value* is a recipe giving one value per note: a Pattern, or a
    callable that is neither a pitch collection (callable for indexing, and a
    value) nor a :class:`Bind` (stored, and evaluated by each reader)."""
    return not isinstance(value, Bind) and (
        isinstance(value, Pattern)
        or (callable(value) and not _is_pitch_collection_value(value)))


def _split_recipes(pfields, mfields, inst):
    """``(plain, recipes)`` from the fields and instrument given to a constructor.

    Each is a dict with ``pfields``, ``mfields`` and ``inst``. A plain value
    goes to the root and is inherited. A recipe (:func:`_is_per_note`) gives
    one value per note; stored at the root, it reached every note as itself
    and failed when played. ``recipes['group']`` repeats a group given as a
    plain value, which outranks the family an ensemble instrument brings.
    """
    def named(fields, name, empty):
        if fields is None:
            return {}
        if isinstance(fields, (list, tuple, set, frozenset)):
            return {field: empty for field in fields}
        if isinstance(fields, Mapping):
            return dict(fields)         # a copy: the caller's dict is theirs
        raise TypeError(
            f"{name} must be a dict of values or a list of names; got "
            f"{type(fields).__name__}: {fields!r}")

    pfields = named(pfields, 'pfields', 0.0)
    mfields = named(mfields, 'mfields', '')
    per_note_inst = (inst is not None and _is_per_note(inst)
                     and not isinstance(inst, (Instrument, Effect)))
    plain = {
        'pfields': {k: _coerce_set_pfield_value(k, v)
                    for k, v in pfields.items() if not _is_per_note(v)},
        'mfields': {k: v for k, v in mfields.items() if not _is_per_note(v)},
        'inst': None if per_note_inst else inst,
    }
    recipes = {
        'pfields': {k: v for k, v in pfields.items() if _is_per_note(v)},
        'mfields': {k: v for k, v in mfields.items() if _is_per_note(v)},
        'inst': inst if per_note_inst else None,
        'group': plain['mfields'].get('group'),
    }
    return plain, recipes


def _top_down(tree):
    """Node ids, every parent before its children."""
    queue = [tree.root]
    for node in queue:
        queue.extend(tree.successors(node))
    return queue


def _is_pitch_collection_value(value):
    """Pitch collections define ``__call__`` (index delegation), so they must
    be excluded from the callable/distributable classification in setters and
    treated as static values instead."""
    return isinstance(value, _pitch_types()[3])


#: For the two pfields whose own unit is fixed: how each typed unit becomes it.
_UNITS_OF_PFIELD = {
    'freq': {'frequency': lambda u: u, 'midi': lambda u: u.frequency,
             'midicent': lambda u: u.frequency},
    'amp': {'amplitude': lambda u: u, 'decibel': lambda u: u.amplitude},
}


def _unit_to_pfield(key, value):
    """The number a synth expects for a typed unit such as ``decibel(-12)``.

    The engine gets a bare number, and a unit used to arrive as its own:
    ``amp=decibel(-12)`` played at a gain of -12 and ``freq=midi(69)`` at 69
    Hz. ``freq`` is hertz and ``amp`` is linear gain, so there the unit is
    converted, or refused when it cannot be one. No other control has a unit
    Klotho knows; it gets the plain number, as before. A unit holding several
    values is a chord, like a tuple.
    """
    known = _UNITS_OF_PFIELD.get(key)
    if known is not None:
        if value.unit_type not in known:
            raise TypeError(
                f"{key} cannot be given in {value.unit_type}: {value}. "
                f"Use one of: {', '.join(known)}."
            )
        value = known[value.unit_type](value)
    number = value.magnitude.astype(float) if key in _UNITS_OF_PFIELD else value.magnitude
    return number.item() if number.ndim == 0 else tuple(number.tolist())


def _coerce_set_pfield_value(key, value):
    """Set-time normalization of a pfield value.

    - NumPy scalars become Python scalars; NumPy arrays and lists are
      rejected (ambiguous: a tuple means a chord/poly value, a Pattern
      cycles). A list was stored, and refused when it was played.
    - For the ``freq`` key: a pitch-name string becomes a :class:`Pitch`
      (parsed eagerly so typos fail at set time); a ``Chord``/``Voicing``
      becomes a tuple of its member Pitches (a chord); any other pitch
      collection is rejected as ambiguous (sequence vs simultaneity).
    - A typed unit becomes the number the synth expects: ``midi(69)`` is 440
      for ``freq``, ``decibel(-6)`` is 0.501 for ``amp``.
    - Tuples are normalized element-wise.

    Rich values (``Pitch``, ``Fraction``) are stored as-is in the tree and
    lowered to floats at playback assembly.
    """
    Pitch, Chord, Voicing, PitchCollectionBase = _pitch_types()

    if isinstance(value, Bind):
        return value
    if isinstance(value, Unit):
        value = _unit_to_pfield(key, value)
    if isinstance(value, _np.generic):
        return value.item()
    if isinstance(value, (_np.ndarray, list)):
        what = 'list' if isinstance(value, list) else 'numpy array'
        raise TypeError(
            f"set_pfields got a {what} for '{key}'; use a tuple for a "
            f"chord/poly value, or Pattern([...]) to cycle values across nodes"
        )
    if key == 'freq':
        if isinstance(value, str) and value:
            return Pitch(value)
        if isinstance(value, (Chord, Voicing)):
            return tuple(value.pitches)
        if isinstance(value, PitchCollectionBase):
            raise TypeError(
                f"A {type(value).__name__} is ambiguous for 'freq' (it can "
                f"model a sequence or a simultaneity). Use freq=coll.freqs "
                f"for a chord, Pattern(coll.freqs) to cycle across nodes, "
                f"or coll.as_voicing() for an explicit simultaneity."
            )
    if isinstance(value, tuple):
        return tuple(_coerce_set_pfield_value(key, v) for v in value)
    return value


class Parametron(Chronon):
    """
    An enhanced Chronon that includes parameter field access.
    
    Extends the basic temporal event data (start, duration, etc.) with 
    access to musical parameters stored in a synchronized ParameterTree.
    """
    
    __slots__ = ('_pt',)

    def __init__(self, node_id: int, ut, pt: ParameterTree, group=None):
        """
        Initialize a Parametron.

        Parameters
        ----------
        node_id : int
            The node ID in the rhythm tree.
        ut : TemporalUnit or CompositionalUnit
            The temporal unit providing temporal data.
        pt : ParameterTree
            The parameter tree providing field values (including instrument via
            ``pt.get(node_id, 'instrument')``).
        group : tuple of int or None, optional
            The tie-group members when this event is a tied group (head
            first); parameter reads stay head-anchored (charter sect4).
        """
        super().__init__(node_id, ut, group=group)
        self._pt = pt

    def _resolve_bind(self, key, value):
        resolver = getattr(self._ut, '_resolve_bound_value', None)
        if resolver is not None:
            return resolver(self._node_id, key, value)
        return value

    def _bind_key_set(self):
        """Field keys that may hold a Bind, or ``None`` when unknowable.

        ``None`` means "resolve every key" (no bind index available, or the
        index cache is suspended inside a write batch — recomputing the
        all-nodes scan per event would cost more than the skipped calls).
        """
        ut = self._ut
        getter = getattr(ut, '_bind_field_keys', None)
        if getter is None:
            return None
        rt = getattr(ut, '_rt', None)
        if rt is not None and getattr(rt, '_write_batch_depth', 0):
            return None
        return getter()

    @property
    def pfields(self):
        """
        Get parameter field values for this event (for playback, etc.).
        
        Returns pfield values with instrument fallback.  When the governing
        instrument is a Kit, defaults come from the resolved member (based
        on the selector pfield at this node), not the Kit shell.
        
        Returns
        -------
        dict
            Dictionary of parameter field names and values
        """
        result = {}
        inst = self._resolve_instrument()
        effective = _resolve_kit_member(inst, self._pt, self._node_id) if inst is not None else inst
        eff_pfields = None
        if effective is not None and hasattr(effective, 'pfields'):
            eff_pfields = effective.pfields
            result.update(eff_pfields)
        bind_keys = self._bind_key_set()
        pt = self._pt
        nid = self._node_id
        for k in pt.pfields:
            v = pt.get_pfield(nid, k)
            if bind_keys is None or k in bind_keys:
                v = self._resolve_bind(k, v)
            if v is not None:
                result[k] = v
            elif eff_pfields is not None and k in eff_pfields:
                result[k] = eff_pfields[k]
        # A family-name selector rotates to a concrete member per leaf;
        # surface the member key (matching the defaults merged above) so
        # the lowered voice events resolve the same member downstream.
        if isinstance(inst, Kit):
            sel = result.get(inst.selector)
            concrete = _concretize_family_selector(inst, sel, self._pt, self._node_id)
            if concrete is not sel:
                result[inst.selector] = concrete
        return result

    @property
    def mfields(self):
        """
        Get meta field values for this event.
        
        Returns
        -------
        dict
            Dictionary of meta field names and values
        """
        bind_keys = self._bind_key_set()
        pt = self._pt
        nid = self._node_id
        return {k: self._resolve_bind(k, pt.get_mfield(nid, k))
                if (bind_keys is None or k in bind_keys)
                else pt.get_mfield(nid, k)
                for k in pt.mfields}

    def _resolve_instrument(self):
        return self._pt.get_instrument(self._node_id)

    def get_pfield(self, key: str, default=None):
        """Resolved parameter-field value for this event (``default`` when unset)."""
        value = self._resolve_bind(key, self._pt.get_pfield(self._node_id, key))
        return default if value is None else value

    def get_mfield(self, key: str, default=None):
        """Resolved meta-field value for this event (``default`` when unset)."""
        value = self._resolve_bind(key, self._pt.get_mfield(self._node_id, key))
        return default if value is None else value

    def __getitem__(self, key: str):
        if key in _PARAMETRON_TEMPORAL_ATTRS:
            return getattr(self, key)
        v = self.get_pfield(key)
        if v is not None:
            return v
        return self.get_mfield(key)


class UCNodeSelector(UTNodeSelector):
    """Selector for :class:`CompositionalUnit` owners.

    Extends :class:`UTNodeSelector` with UC-specific verbs that delegate to
    the owning UC's parameter / envelope / slur / instrument mutators. Existing
    UC setter semantics
    (callable-per-node, Pattern-cycling, static tuple-as-poly-event,
    ``include_rests`` filtering, ensemble-family side effects, slur/envelope
    healing) are preserved verbatim.
    """

    # --- Parameter verbs ---
    def set_pfields(self, include_rests: bool = False, **kwargs) -> None:
        """Set parameter field values on every selected node."""
        return self._owner.set_pfields(
            self, include_rests=include_rests, **kwargs
        )

    def set_mfields(self, include_rests: bool = False, **kwargs) -> None:
        """Set meta field values on every selected node."""
        return self._owner.set_mfields(
            self, include_rests=include_rests, **kwargs
        )

    def set_instrument(self, instrument, include_rests: bool = False):
        """Assign an instrument (or Pattern/callable thereof) to the selection."""
        return self._owner.set_instrument(self, instrument, include_rests=include_rests)

    def apply_envelope(self, envelope, pfields, *, offset=0, take=None,
                       scope: str = 'span', control: bool = False,
                       endpoint: bool = True):
        """Apply an envelope to the selection. See :meth:`CompositionalUnit.apply_envelope`."""
        return self._owner.apply_envelope(
            envelope, pfields, node=self,
            offset=offset, take=take, scope=scope,
            control=control, endpoint=endpoint,
        )

    def apply_slur(self, *, offset=0, take=None, mode: str = 'span'):
        """Apply a slur over the selection. See :meth:`CompositionalUnit.apply_slur`."""
        return self._owner.apply_slur(
            node=self, offset=offset, take=take, mode=mode,
        )

    def clear_parameters(self) -> None:
        """Clear parameter values on every selected node (and its subtree)."""
        for n in self._ids:
            self._owner.clear_parameters(n)

    def set(self, *, inst=None, include_rests: bool = False,
            pfields=None, mfields=None, **fields):
        """Set instrument and auto-routed fields in one call across the
        selection. See :meth:`CompositionalUnit.set`."""
        return self._owner.set(
            self, inst=inst, include_rests=include_rests,
            pfields=pfields, mfields=mfields, **fields,
        )

    # --- Per-node getters (return list aligned with self._ids) ---
    def get_pfield(self, key: str, default=None) -> list:
        """Per-node pfield values, one per selected node."""
        return [self._owner.get_pfield(n, key, default) for n in self._ids]

    def get_mfield(self, key: str, default=None) -> list:
        """Per-node mfield values, one per selected node."""
        return [self._owner.get_mfield(n, key, default) for n in self._ids]

    def get_instrument(self) -> list:
        """Per-node resolved instruments, one per selected node."""
        return [self._owner.get_instrument(n) for n in self._ids]


class UCNodeHandle(UTNodeHandle):
    """Node handle for :class:`CompositionalUnit` owners.

    Extends :class:`UTNodeHandle` with the parameter surface — set/get
    pfields, mfields, and instruments, apply envelopes and slurs — all
    delegating to the owning UC with this node as the target.
    """

    def set_pfields(self, include_rests: bool = False, **kwargs):
        """Set parameter fields at this node; see :meth:`CompositionalUnit.set_pfields`."""
        return self._owner.set_pfields(self.id, include_rests=include_rests, **kwargs)

    def set_mfields(self, include_rests: bool = False, **kwargs):
        """Set meta fields at this node; see :meth:`CompositionalUnit.set_mfields`."""
        return self._owner.set_mfields(self.id, include_rests=include_rests, **kwargs)

    def set_instrument(self, instrument, include_rests: bool = False):
        """Assign an instrument at this node; see :meth:`CompositionalUnit.set_instrument`."""
        return self._owner.set_instrument(self.id, instrument, include_rests=include_rests)

    def apply_envelope(self, envelope, pfields, *, offset=0, take=None,
                       scope: str = 'span', control: bool = False,
                       endpoint: bool = True):
        """Apply an envelope over this node's subtree; see :meth:`CompositionalUnit.apply_envelope`."""
        return self._owner.apply_envelope(
            envelope, pfields, node=self.id,
            offset=offset, take=take, scope=scope,
            control=control, endpoint=endpoint,
        )

    def apply_slur(self, *, offset=0, take=None, mode: str = 'span'):
        """Slur this node's subtree; see :meth:`CompositionalUnit.apply_slur`."""
        return self._owner.apply_slur(
            node=self.id, offset=offset, take=take, mode=mode
        )

    def clear_parameters(self):
        """Clear parameters on this node and its subtree; see :meth:`CompositionalUnit.clear_parameters`."""
        return self._owner.clear_parameters(self.id)

    def set(self, *, inst=None, include_rests: bool = False,
            pfields=None, mfields=None, **fields):
        """Set instrument and auto-routed fields in one call; see :meth:`CompositionalUnit.set`."""
        return self._owner.set(
            self.id, inst=inst, include_rests=include_rests,
            pfields=pfields, mfields=mfields, **fields,
        )

    @property
    def pfields(self):
        """dict : Effective pfield values at this node (inherited + overrides)."""
        return {
            key: self._owner.get_pfield(self.id, key)
            for key in self._owner._rt.pfields
        }

    @property
    def mfields(self):
        """dict : Effective mfield values at this node (inherited + overrides)."""
        return {
            key: self._owner.get_mfield(self.id, key)
            for key in self._owner._rt.mfields
        }

    @property
    def instrument(self):
        """Instrument or None : The instrument governing this node (ancestor walk)."""
        return self._owner.get_instrument(self.id)

    def get_pfield(self, key: str, default=None):
        """Effective pfield value at this node (``default`` when unset)."""
        return self._owner.get_pfield(self.id, key, default)

    def get_mfield(self, key: str, default=None):
        """Effective mfield value at this node (``default`` when unset)."""
        return self._owner.get_mfield(self.id, key, default)

    def get_instrument(self):
        """Instrument or None : The instrument governing this node (ancestor walk)."""
        return self._owner.get_instrument(self.id)


class CompositionalUnit(TemporalUnit):
    """
    A TemporalUnit enhanced with hierarchical parameter management.

    Extends TemporalUnit by using a single fused :class:`CompositionalTree`
    as its internal tree, carrying both rhythmic data (via a rhythm layer)
    and parameter data (via a parameter layer) on one topology. Parameter
    values can be set at any node and automatically propagate to descendant
    events through hierarchical inheritance.

    Attribution -- two separate claims (docket DOC-5, ruling R10)
    -------------------------------------------------------------
    **1. Envelope application follows Haddad.** :meth:`apply_envelope`
    realises what thesis sect8.2.2 calls the Temporal Unit as a
    « reservoir de donnees quelconques » -- "a reservoir of arbitrary
    data": the unit is a carrier for material that is not itself rhythmic.
    That reading is his.

    **2. The fused hierarchical parameter tree is Klotho's OWN.** This is
    verified as an *absence*, not merely unfound: *heritage / herite /
    heriter* ("inheritance / inherits / to inherit") occur **zero times**
    in the thesis, and no occurrence of *parametre* ("parameter") binds a
    parameter to a tree node. Haddad has no notion of a parameter
    inherited down a rhythm tree. Claim it as Klotho's; do not read the
    shared vocabulary as inherited design.

    On the NAME (kept per ruling R10, a rename to ``ParametricUnit`` was
    considered and declined). Haddad's own *unite compositionnelle*
    ("compositional unit") names « l'ensemble des divisions temporelles »
    -- "the set of temporal divisions" -- so on *his* usage Klotho's
    analogue of the term would be :class:`~klotho.thetos.composition.score.Score`,
    not this class. But the term is **Emmanuel Nunes's**, and in Nunes's
    sense -- « restreinte, discrete, composee... d'une gestualite locale et
    localement accomplie », "restricted, discrete, composed... of a local
    gesturality locally accomplished" -- it is a bounded local gesture,
    which is exactly what a ``CompositionalUnit`` is. The tension lives
    inside Haddad, who borrows a local term for an aggregate; Klotho
    matches Nunes.

    Parameters
    ----------
    span : Union[int, Fraction], default=1
        Number of measures the unit spans: TemporalUnit's rule (a positive
        integer or Fraction; bool and every float refused)
    tempus : Union[Meas, Fraction, int, str], default='4/4'
        Time signature (e.g., '4/4', Meas(4,4))
    prolatio : Union[tuple, str], default='d'
        Subdivision pattern (tuple) or type ('d', 'r', 'p', 's')
    beat : Union[None, Fraction, int, float, str], optional
        Beat unit for tempo (e.g., Fraction(1,4) for quarter note)
    bpm : Union[None, int, float], optional
        Beats per minute
    inst : Instrument, str, Pattern, callable, or None, optional
        Instrument for the whole unit. A Pattern or a callable gives one per
        note, as in :meth:`set_instrument` on the leaves.
    mfields : Union[dict, list, None], optional
        Meta fields to initialize, in the same forms as *pfields* (names in a
        list start empty). A ``'group'`` field is always present.
    pfields : Union[dict, list, None], optional
        Parameter fields to initialize. Can be:
        - dict: {field_name: value, ...}. A plain value or a ``Bind`` is set
          at the root and every note inherits it. A Pattern or a callable
          gives one value per sounding note, exactly as
          ``uc.leaves.set_pfields(field_name=...)`` does.
        - list: [field_name1, field_name2, ...] (defaults to 0.0)
        - None: No parameter fields initially

    Notes
    -----
    Outside a :class:`~klotho.thetos.composition.score.Score`, a
    ``CompositionalUnit`` always starts at time 0 and its duration is
    fixed after construction.  Placement and duration editing are handled
    by :class:`~klotho.thetos.composition.score.ScoreItem` once the UC
    has been added to a Score.

    There is no shadow ParameterTree: rhythm and parameters live on the
    same fused tree. The :attr:`pt` property builds an effective
    ParameterTree snapshot (node ids preserved) on demand.

    Attributes
    ----------
    pt : ParameterTree
        Effective parameter tree snapshot derived from the fused tree
        (a new object on each access; mutating it does not affect the unit)
    pfields : list
        List of all available parameter field names
    """

    _node_selector_class = UCNodeSelector
    _node_handle_class = UCNodeHandle
    _tree_class = CompositionalTree

    def __init__(self,
                 span     : Union[int, Fraction]                   = 1,
                 tempus   : Union[Meas, Fraction, int, str]        = _UT_UNSET,
                 prolatio : Union[tuple, str]                      = 'd',
                 beat     : Union[None, Fraction, int, float, str] = None,
                 bpm      : Union[None, int, float]                = None,
                 inst     : Union[Instrument, None]                = None,
                 mfields  : Union[dict, list, None]                = None,
                 pfields  : Union[dict, list, None]                = None):
        
        self._bind_memo = {}
        self._bind_active = set()

        super().__init__(span, tempus, prolatio, beat, bpm)
        
        plain, recipes = _split_recipes(pfields, mfields, inst)
        self._rt.set_mfields(self._rt.root, **{'group': 'default', **plain['mfields']})
        self._rt.set_pfields(self._rt.root, **plain['pfields'])

        self._slur_specs = {}
        self._next_slur_id = 0
        self._control_envelopes: dict[int, dict] = {}
        # Envelopes written into the notes (``control=False``). Same
        # descriptors and same id counter as the control ones, kept apart
        # because nothing here reaches the playback engine.
        self._baked_envelopes: dict[int, dict] = {}
        # What each live envelope of either mode knows about its notes; see
        # ``_new_envelope_record``.
        self._envelope_records: dict[int, dict] = {}
        # Handles of baked envelopes that were wholly drawn over.
        self._overdrawn_envelopes: set[int] = set()
        self._next_envelope_id = 0
        self._next_envelope_split_group = 0
        self._mirror_id_map = None
        self._mirror_bind_targets = None
        self._watch_tree()

        if plain['inst'] is not None:
            self.set_instrument(self._rt.root, plain['inst'])
            if plain['mfields'].get('group'):
                # An instrument taken from an ensemble brings its family as
                # the group; a group given by name is the later word.
                self._rt.set_mfields(self._rt.root, group=plain['mfields']['group'])
        self._write_recipes(recipes)

    def _write_recipes(self, recipes, node_groups=()):
        """Give every sounding note its value from each Pattern or function
        found by :func:`_split_recipes`.

        In the order of :meth:`set`: instruments, meta fields, parameter
        fields, so that a function for a parameter can read the meta field of
        its note, and a seeded draw falls the same way through either door.
        Call it when the unit is complete: a function may ask its note for
        anything. ``node_groups``, ``(node, group)`` pairs from the top down,
        are groups that nodes brought with them; like one given by name, they
        outrank the family an ensemble instrument brings.
        """
        leaves = self._rt.leaf_nodes
        if recipes['inst'] is not None:
            self.set_instrument(leaves, recipes['inst'])
            if recipes['group']:
                self.set_mfields(leaves, group=recipes['group'])
            for node, group in node_groups:
                self._rt.set_mfields(node, group=group)
        if recipes['mfields']:
            self.set_mfields(leaves, **recipes['mfields'])
        if recipes['pfields']:
            self.set_pfields(leaves, **recipes['pfields'])

    def _watch_tree(self):
        """Hear what happens on the tree, whichever door it came through."""
        self._rt.set_id_state_observer(self._relocate_id_keyed_state)
        self._rt._authorship_observer = self._note_authorship
        # What the surface was before the edit now being healed: only against
        # it can a note that grew be told from one that was left out.
        self._surface_before = self._read_surface()

    def __setstate__(self, state):
        """Restore a pickled unit, one saved by an older version included."""
        self.__dict__.update(state)
        if '_envelope_records' in state:
            return
        self._baked_envelopes = {}
        self._envelope_records = {}
        self._overdrawn_envelopes = set()
        for env_id, desc in getattr(self, '_control_envelopes', {}).items():
            # Which notes were written over since is not in the file, so the
            # envelope is read as the author of the notes it was baked into.
            leaves = [n for n in desc.get('baked_leaves') or ()
                      if n in self._rt]
            for leaf in leaves:
                raw = self._rt._rx[leaf]
                for pfield in desc['pfields']:
                    if type(raw.get(pfield)) is float:
                        raw[pfield] = EnvelopeValue(raw[pfield], env_id)
            self._envelope_records[env_id] = self._new_envelope_record(
                desc['pfields'], self._governed_leaves(desc))
        self._watch_tree()

    @classmethod
    def from_rt(cls, rt: RhythmTree, beat: Union[None, Fraction, int, float, str] = None, bpm: Union[None, int, float] = None, pfields: Union[dict, list, None] = None, mfields: Union[dict, list, None] = None, inst: Union[Instrument, None] = None):
        """
        Create a CompositionalUnit from an existing RhythmTree.
        
        Parameters
        ----------
        rt : RhythmTree
            Source rhythm tree whose structure is adopted.
        beat : Fraction, int, float, str, or None, optional
            Beat unit for tempo calculation.
        bpm : int, float, or None, optional
            Beats per minute.
        pfields : dict, list, or None, optional
            Parameter fields to initialize.
        mfields : dict, list, or None, optional
            Meta fields to initialize.
        inst : Instrument or None, optional
            Instrument to assign to the root node.
            
        Returns
        -------
        CompositionalUnit
            A new CompositionalUnit with the rhythm tree's structure.
        """
        return cls(span     = rt.span,
                   tempus   = rt.meas,
                   prolatio = rt.subdivisions,
                   beat     = beat,
                   bpm      = bpm,
                   pfields  = pfields,
                   mfields  = mfields,
                   inst     = inst)
        
    @classmethod
    def from_tree(cls, tree, denom: int = 8,
                  beat: Union[None, Fraction, int, float, str] = None,
                  bpm: Union[None, int, float] = None,
                  inst: Union[Instrument, None] = None,
                  tempus: Union[Meas, Fraction, int, str, None] = None,
                  span: Union[int, float, Fraction] = 1,
                  head_weight: int = 1,
                  pfields: Union[dict, list, None] = None,
                  mfields: Union[dict, list, None] = None):
        """
        Create a CompositionalUnit whose rhythm is an arbitrary tree.

        Accepts a plain :class:`~klotho.topos.graphs.trees.Tree` or a
        :class:`~klotho.topos.formal_grammars.derivation.DerivationTree`
        (converted via ``to_tree()``, copying every ``data`` payload).

        Rhythm comes from each node's ``proportion`` attribute (default 1
        when absent); the nested prolatio is rebuilt from the topology.
        Negative proportions (rests) pass through unchanged.

        The meter is resolved in precedence order:

        1. an explicit ``tempus`` argument wins;
        2. else, if the root node has a ``proportion`` attribute,
           ``tempus = Meas(root_proportion, denom)``;
        3. else — the normal case for derivation trees, whose conversion
           writes no root proportion — ``tempus`` is the sum of the root's
           child proportions over ``denom``.

        ``span`` defaults to 1 measure of the resolved tempus.

        Every other node attribute is copied into the corresponding node's
        **mfields**, so a derivation tree with ``chord`` payloads yields a
        UC where ``leaf.mfields['chord']`` is the chord. Two kinds are not
        copied: tree bookkeeping (``label``, ``meta``), and every key the
        new unit owns or derives itself -- the rhythm's ``proportion``,
        ``tied``, ``metric_duration`` and ``metric_onset``, and the real
        times ``real_onset`` and ``real_duration``. ``proportion`` becomes
        the rhythm; the others are dropped, because the unit derives its
        own timing from that rhythm and its tempo, and no field can take
        those names (ruling R39).

        Parameters
        ----------
        tree : Tree or DerivationTree
            The source tree.
        denom : int, optional
            Meter denominator for the derived tempus. Default is 8.
        beat, bpm : optional
            Tempo, as in the constructor.
        inst : Instrument or None, optional
            Instrument for the root node.
        tempus : optional
            Explicit time signature (overrides derivation from the tree).
        span : int, float, or Fraction, optional
            Number of measures the unit spans, as in the constructor.
            Default is 1.
        head_weight : int, optional
            Only used for DerivationTree input: the rightmost child of
            every expansion gets this proportion (all others get 1),
            exactly as in :meth:`DerivationTree.prolatio`. Default is 1.
        pfields, mfields : dict, list, or None, optional
            Fields to initialize, as in the constructor.

        Returns
        -------
        CompositionalUnit
        """
        from klotho.topos.formal_grammars.derivation import DerivationTree

        if isinstance(tree, DerivationTree):
            data_keys = sorted({k for node in tree.walk() for k in node.data})
            derivation = tree
            tree = derivation.to_tree(**{k: k for k in data_keys})
            if head_weight != 1 and derivation.children:
                stack = [(derivation, tree.root)]
                while stack:
                    dnode, tnode = stack.pop()
                    children = list(tree.successors(tnode))
                    for i, (dchild, tchild) in enumerate(zip(dnode.children, children)):
                        weight = head_weight if i == len(dnode.children) - 1 else 1
                        tree.set_node_data(tchild, proportion=weight)
                        stack.append((dchild, tchild))

        def proportion_of(node):
            return tree[node].get('proportion', 1)

        def build_s(node):
            parts = []
            for child in tree.successors(node):
                if tree.successors(child):
                    parts.append((proportion_of(child), build_s(child)))
                else:
                    parts.append(proportion_of(child))
            return tuple(parts)

        subdivisions = build_s(tree.root) or (1,)

        if tempus is None:
            root_proportion = tree[tree.root].get('proportion')
            if root_proportion is not None:
                tempus = Meas(int(abs(root_proportion)), denom)
            else:
                child_sum = sum(abs(proportion_of(c)) for c in tree.successors(tree.root))
                tempus = Meas(int(child_sum) if child_sum else 1, denom)

        plain, recipes = _split_recipes(pfields, mfields, inst)
        new_uc = cls(span=span, tempus=tempus, prolatio=subdivisions,
                     beat=beat, bpm=bpm, **plain)

        # The unit's own reserved keys are asked of it, not restated here,
        # so this skip and the field doors' refusal cannot drift apart.
        skip = new_uc._rt._param_layer.reserved_keys(new_uc._rt) | {'label', 'meta'}

        if list(tree.successors(tree.root)):
            mapping = tree.map_parallel_nodes(new_uc._rt)
        else:
            mapping = {tree.root: new_uc._rt.root}

        for old_node, new_node in mapping.items():
            fields = {k: v for k, v in dict(tree[old_node]).items()
                      if k not in skip and v is not None}
            if fields:
                new_uc._rt.set_mfields(new_node, **fields)

        # After the tree's own fields: a function may read them.
        new_uc._write_recipes(recipes, [
            (mapping[n], tree[n]['group']) for n in _top_down(tree)
            if tree[n].get('group') is not None])
        return new_uc

    @classmethod
    def from_ut(cls, ut: TemporalUnit, pfields: Union[dict, list, None] = None, mfields: Union[dict, list, None] = None, inst: Union[Instrument, None] = None):
        """
        Create a CompositionalUnit from an existing TemporalUnit.
        
        Parameters
        ----------
        ut : TemporalUnit
            Source temporal unit whose timing and structure are adopted.
        pfields : dict, list, or None, optional
            Parameter fields to initialize.
        mfields : dict, list, or None, optional
            Meta fields to initialize.
        inst : Instrument or None, optional
            Instrument to assign to the root node.
            
        Returns
        -------
        CompositionalUnit
            A new CompositionalUnit with the temporal unit's structure.
        """
        plain, recipes = _split_recipes(pfields, mfields, inst)
        new_uc = cls(
            span     = ut.span,
            tempus   = ut.tempus,
            prolatio = ut.prolationis,
            beat     = ut.beat,
            bpm      = ut.bpm,
            **plain,
        )
        new_uc._offset = ut._offset
        new_uc._invalidate_timing_cache()
        # After the offset: a function may read when its note sounds.
        new_uc._write_recipes(recipes)
        return new_uc
    
    def _extract_parameter_tree(self) -> ParameterTree:
        """Extract a standalone ParameterTree snapshot from the fused tree.

        Node ids are preserved so the snapshot lines up with ``self._rt``. Raw
        per-node overrides (not flattened effective values) are copied, along
        with the pfield/mfield registries and instrument bindings.
        """
        src = self._rt
        pt = ParameterTree.from_tree_structure(src)
        pt.register_pfields(src.pfield_names)
        pt.register_mfields(src.mfield_names)
        # Raw payload -> raw payload, so the filter is on STORAGE keys
        # (mfields are namespaced there) and the encoding travels intact.
        keys = src._param_layer.storage_keys()
        for node in src.nodes:
            raw = src._rx[node]
            if isinstance(raw, dict):
                own = {k: v for k, v in raw.items() if k in keys}
                if own:
                    pt._rx[node].update(own)
        for node, inst in src.node_instruments.items():
            pt.set_instrument(node, inst)
        pt._param_layer._effective_cache = None
        return pt

    def _copy_pt_node_data(self, target_cu: 'CompositionalUnit', mapping: dict[int, int]) -> None:
        """Carry the parameter layer onto a copy, PRESERVING OVERRIDE PLACEMENT.

        Used by :meth:`from_subtree` and by :meth:`_copy_rebuild` (which is the
        ``copy()`` path for every ``CompositionalUnit`` SUBCLASS), and through
        ``from_subtree`` by ``decompose``.

        This copies RAW per-node overrides, exactly as
        :meth:`_extract_parameter_tree` and :meth:`_mirror_param_state` already
        do, and then writes what the extracted subtree INHERITED FROM OUTSIDE
        itself at the destination root only.

        It used to write ``pfield_items``/``mfield_items`` -- the EFFECTIVE
        (inherited) values -- at every mapped node, which materialized an
        override everywhere and destroyed the inheritance structure while the
        values still read correctly. A later rewrite at the copy's root then
        changed nothing below it: **the composer edited the score and heard the
        old music** (docket AUD-6, ruling R32, wishlist NEW-45).

        Two consequences worth naming, because neither is obvious:

        * **A ``Bind`` is carried, not resolved.** The old flattening copied a
          root-held ``Bind`` onto every node, so each leaf became its own read
          set of one -- a ``Bind.index`` field then raised on every read of the
          copy, and a ctx-reading ``Bind`` that does not self-identify as
          selection-reading flattened a pan spread or a per-note ramp with no
          message at all (docket AUD-7). Placing the ``Bind`` once, at the node
          that held it, restores its read set.
        * **A ``Bind`` inherited from OUTSIDE the extract lands at the
          destination root and stays live**, so it re-draws over the extract's
          own leaves. That is ruling **R33** -- *"we copy the ``Bind`` itself,
          not the drawn value"* -- applied unchanged; it is not a special case
          for extraction. A composer who wants the draws frozen bakes them with
          a bare lambda, which is evaluated once and survives copying.
        """
        src = self._rt
        dst = target_cu._rt
        dst.register_pfields(src.pfield_names)
        dst.register_mfields(src.mfield_names)

        # The subtree root is the one mapped source node whose parent is NOT
        # itself mapped. That identifies it without needing the caller to pass
        # it, and it is exact at both call sites: ``from_subtree`` maps a branch
        # plus its descendants, and ``_copy_rebuild`` maps the whole tree, whose
        # root has no parent at all.
        src_root = None
        for old_node in mapping:
            if src.parent(old_node) not in mapping:
                src_root = old_node
                break

        # 1. Raw overrides, verbatim, at their own nodes. The filter is on
        #    STORAGE keys, not names, so namespaced mfields survive -- filtering
        #    on ``pfields | mfields`` would silently drop every mfield.
        keys = src._param_layer.storage_keys()
        for old_node, new_node in mapping.items():
            raw = src._rx[old_node]
            if not isinstance(raw, dict):
                continue
            own = {k: v for k, v in raw.items() if k in keys}
            if own:
                dst._rx[new_node].update(own)

        # 2. What the subtree inherited from ancestors that are NOT coming
        #    along, re-homed at the destination root. Without this an extracted
        #    branch loses everything set above it. The effective payload is
        #    already in storage-key form and holds only values somebody actually
        #    wrote -- registry defaults never enter it -- so this materializes no
        #    default. It is written last because effective already carries the
        #    node's own overrides at the correct precedence.
        #
        #    It is written at ``dst.root`` rather than at ``mapping[src_root]``,
        #    and the two differ in one real case: extracting a LEAF. There
        #    ``from_subtree`` takes its single-node arm and the ``(1,)`` S-form
        #    fallback builds root + one child, so the source leaf maps to the
        #    CHILD and the destination root is a synthetic wrapper. Writing the
        #    payload onto that child would re-create the very defect this method
        #    exists to fix -- a later ``set_pfields(root, ...)`` on the fragment
        #    would be shadowed by the child's own override and reach nothing.
        #    ``decompose`` produces exactly these single-leaf fragments, so this
        #    is the common path, not a corner.
        #
        #    Precisely what this does and does NOT promise, because an
        #    adversarial verifier read the second half as a surviving defect:
        #    it puts what the leaf INHERITED at the fragment's root, so a later
        #    root write cascades. It does not, and must not, dislodge an
        #    override the source leaf AUTHORED -- step 1 keeps that at the leaf,
        #    where a root write is correctly shadowed by it. That is exactly how
        #    the SOURCE answers: measured, a leaf carrying its own ``amp`` is
        #    unmoved by a root write while a leaf carrying none follows it. A
        #    fragment that cascaded over an authored value would be erasing the
        #    authored-vs-inherited distinction this method exists to preserve.
        #    Both directions are pinned in
        #    ``tests/test_af2_raw_override_placement.py``.
        if src_root is not None:
            src._param_layer._build_effective(src)
            inherited = src._param_layer._effective_cache.get(src_root)
            if inherited:
                dst._rx[dst.root].update(inherited)

        # Raw writes bypass the layer's own invalidation, so drop the cache the
        # same way :meth:`_extract_parameter_tree` does.
        dst._param_layer._effective_cache = None

    def _copy_pt_instruments(self, target_cu: 'CompositionalUnit', mapping: dict[int, int]) -> None:
        for old_node, inst in self._rt.node_instruments.items():
            new_node = mapping.get(old_node)
            if new_node is not None:
                target_cu._rt.set_instrument(new_node, inst)

    def _mirror_param_state(self, source_uc: 'CompositionalUnit') -> None:
        """Copy raw parameter-layer state from a same-SHAPE source UC.

        Preserves per-node override placement (inheritance structure), the
        pfield/mfield registries, and instrument bindings.

        Node ids are NOT assumed to match. This is called by the three
        rebuild-from-prolatio recipes (``_scaled``'s CompositionalUnit arm,
        ``modulate_tempo``, ``modulate_tempus``), and a source that has been
        mutated since construction no longer numbers depth-first -- a
        ``subdivide``d 4/4 carries leaves (5, 6, 2, 3, 4) while its rebuild
        numbers them (2, 3, 4, 5, 6). Copying by raw id therefore ROTATED the
        music, and after a ``remove_subtree`` it dropped a value and let the
        pfield default resurface as real music. The two trees share their
        shape (same prolationis), so the correspondence is positional:
        :meth:`~klotho.topos.graphs.trees.Tree.map_parallel_nodes` walks both
        in lockstep and raises on a shape mismatch rather than guessing.

        The one shape the rebuild does NOT mirror is a source with a bare
        root. No public verb produces one any more: the constructor refuses
        it, and ``prune``, ``remove_subtree``, ``prune_leaves``,
        ``prune_to_depth`` and ``extract`` all refuse to reach it (docket
        RT-26, provisional ruling ON-6). The branch below stays as a
        defensive map for a source that got there by a raw graph write:
        ``prolationis`` reports ``(1,)`` there, and rebuilding from ``(1,)``
        gives root + one child -- 2 nodes against the source's 1. That
        divergence is exact and known, so it is mapped, not fatal: root to
        root, as ``from_tree``/``from_subtree`` already map the degenerate
        shape, with the root's raw overrides reaching the rebuilt leaf by
        inheritance.

        The same recipe then copies the slur specs, envelope anchors and
        memoized Bind draws, which are keyed by node id too -- so the
        correspondence is published on the source for :meth:`_copy_slur_specs`,
        :meth:`_give_envelopes_to` and :meth:`_copy_bind_memo` to follow.
        """
        src = source_uc._rt
        dst = self._rt
        if list(src.successors(src.root)):
            mapping = src.map_parallel_nodes(dst)
            bind_targets = {s: (d,) for s, d in mapping.items()}
        else:
            mapping = {src.root: dst.root}
            # The degenerate rebuild is root -> root PLUS a leaf the source
            # never had, so a memoized draw has to reach BOTH ends of it. The
            # source's root is simultaneously the unit's only EVENT -- whose
            # draw the destination now reads at its new leaf -- and a node a
            # caller can inspect directly, which is still the destination's
            # root. One Bind, one drawn value, named at both places rather
            # than re-rolled at either.
            bind_targets = {src.root: (dst.root, *dst.leaf_nodes)}
        dst.register_pfields(src.pfield_names)
        dst.register_mfields(src.mfield_names)
        keys = src._param_layer.storage_keys()
        for src_node, dst_node in mapping.items():
            raw = src._rx[src_node]
            if isinstance(raw, dict):
                own = {k: v for k, v in raw.items() if k in keys}
                if own:
                    dst._rx[dst_node].update(own)
        for src_node, inst in src.node_instruments.items():
            dst_node = mapping.get(src_node)
            if dst_node is not None:
                dst.set_instrument(dst_node, inst)
        dst._param_layer._effective_cache = None
        source_uc._mirror_id_map = mapping
        source_uc._mirror_bind_targets = bind_targets

    def _resolve_governing_instrument_node(self, node: int):
        return self._rt._resolve_governing_instrument_node(node)

    # ------------------------------------------------------------------
    # Late-bound (Bind) value resolution
    # ------------------------------------------------------------------
    def _bind_origin(self, node: int, key: str, value=None) -> int:
        """Nearest ancestor-or-self holding a raw Bind override for *key*.

        Both storage slots are searched -- *key* is a NAME, and a name can
        be registered in both namespaces -- and *value*, when given,
        settles which of the two this resolution belongs to by identity.
        Without that, an mfield Bind resolved against a same-named pfield's
        ancestor and got the wrong read set for its context.
        """
        slots = (key, mfield_storage_key(key))
        for ancestor in reversed(self._rt.branch(node)):
            raw = self._rt._rx[ancestor]
            if not isinstance(raw, dict):
                continue
            for slot in slots:
                held = raw.get(slot)
                if isinstance(held, Bind) and (value is None or held is value):
                    return ancestor
        return node

    def _resolve_bound_value(self, node: int, key: str, value):
        """Resolve *value* if it is a :class:`Bind`; pass anything else through.

        The Bind's callable is evaluated for the reading node with a
        ``DistributionContext`` whose index/total reflect the node's
        position among the leaf descendants of the origin node (the nearest
        ancestor-or-self holding the raw Bind override). Results are
        memoized per ``(node, key)`` so stochastic functions are stable
        across repeated reads and structural edits.

        A memoized draw is served only while *value* is still the very Bind
        it was drawn from (see :class:`_BindDraw`). Replacing the Bind by
        any door -- including the raw ``uc._rt.set_pfields``, which
        announces nothing to this unit -- therefore retires its draw
        without a per-verb invalidation call.
        """
        if not isinstance(value, Bind):
            return value
        memo_key = (node, key)
        # A selection-reading Bind is a pure function of structure, so
        # memoizing it across a structural edit is what makes a pan spread go
        # incoherent: old nodes keep values computed against the old total
        # while new ones use the new one. Stochastic Binds still memoize --
        # that is the point of the memo.
        selection_bound = getattr(value, 'reads_selection', False)
        if not selection_bound:
            memoized = self._bind_memo.get(memo_key)
            if memoized is not None and memoized.bind is value:
                return memoized.value
        if memo_key in self._bind_active:
            raise ValueError(
                f"Bind cycle detected: field '{key}' at node {node} is being "
                f"evaluated while already under evaluation"
            )
        origin = self._bind_origin(node, key, value)
        leaves = self._rt.subtree_leaves(origin)
        try:
            index = leaves.index(node)
        except ValueError:
            index = 0
        total = len(leaves)
        if selection_bound and total < 2 and len(self._rt.leaf_nodes) > 1:
            raise ValueError(
                f"Bind.index for field {key!r} is stored on node {origin}, whose "
                f"read set is that single node -- so every node reading it would "
                f"get index 0 of 1 and the value would be constant. The read set "
                f"is the leaf descendants of the node holding the Bind, so store "
                f"it on the common ancestor of the nodes you want to spread "
                f"across (uc.root.set_pfields({key}=...)) rather than on the "
                f"leaves themselves."
            )
        plan = _context_call_plan(value.fn)
        self._bind_active.add(memo_key)
        try:
            ctx = self._build_node_context(node, index, total)
            result = _call_distributed(value.fn, plan, ctx)
        finally:
            self._bind_active.discard(memo_key)
        if isinstance(result, Bind):
            raise ValueError(
                f"Bind cycle detected: field '{key}' at node {node} resolved "
                f"to another Bind (self-referential pfield read?)"
            )
        if key in self._rt.pfield_names:
            result = _coerce_set_pfield_value(key, result)
        if not selection_bound:
            self._bind_memo[memo_key] = _BindDraw(value, result)
        return result

    def _invalidate_bind_memo(self, nodes=None, keys=None):
        """Drop memoized Bind evaluations for the given nodes/keys.

        ``None`` for either argument means "all". Called when a field is
        re-assigned or removed at a node (invalidating its subtree) and
        when nodes are destroyed.
        """
        if not self._bind_memo:
            return
        if nodes is None and keys is None:
            self._bind_memo.clear()
            return
        node_set = set(nodes) if nodes is not None else None
        key_set = set(keys) if keys is not None else None
        for memo_key in list(self._bind_memo):
            n, k = memo_key
            if ((node_set is None or n in node_set)
                    and (key_set is None or k in key_set)):
                del self._bind_memo[memo_key]

    def _invalidate_bind_memo_subtree(self, targets, keys):
        if not self._bind_memo:
            return
        affected = set()
        for n in targets:
            if n in self._rt:
                affected.add(n)
                affected.update(self._rt.descendants(n))
            else:
                affected.add(n)
        self._invalidate_bind_memo(affected, keys)

    def _resolve_distribution_fields(self, node_id: int):
        inst = self._rt.get_instrument(node_id)
        effective = _resolve_kit_member(inst, self._rt, node_id) if inst is not None else inst
        inst_pfields = effective.pfields if (effective is not None and hasattr(effective, "pfields")) else {}
        pfields = {}
        for key in self._rt.pfields:
            value = self._rt.get_pfield(node_id, key)
            if value is None and key in inst_pfields:
                value = inst_pfields[key]
            if isinstance(value, Bind) and (node_id, key) not in self._bind_active:
                value = self._resolve_bound_value(node_id, key, value)
            pfields[key] = value
        mfields = {}
        for key in self._rt.mfields:
            value = self._rt.get_mfield(node_id, key)
            if isinstance(value, Bind) and (node_id, key) not in self._bind_active:
                value = self._resolve_bound_value(node_id, key, value)
            mfields[key] = value
        is_rest = self._rt[node_id].get("proportion", 1) < 0
        return is_rest, pfields, mfields, inst

    def _build_parent_distribution_view(self, node_id: int) -> Optional[ParentDistributionView]:
        parent_id = self._rt.parent(node_id)
        if parent_id is None:
            return None
        is_rest, pfields, mfields, instrument = self._resolve_distribution_fields(parent_id)
        return ParentDistributionView(
            ref=self._build_node_handle(parent_id),
            is_rest=is_rest,
            pfields=pfields,
            mfields=mfields,
            instrument=instrument,
            _owner=self,
        )

    def _build_node_context(self, node_id: int, index: int, total: int) -> DistributionContext:
        base = super()._build_node_context(node_id, index, total)
        is_rest, pfields, mfields, instrument = self._resolve_distribution_fields(node_id)
        return DistributionContext(
            ref=base.ref,
            index=index,
            total=total,
            is_rest=is_rest,
            pfields=pfields,
            mfields=mfields,
            instrument=instrument,
            _owner=self,
        )

    def _normalize_node_input(self, node):
        if node is None:
            raise ValueError("node selection is required")
        try:
            return self._coerce_node_targets(node)
        except TypeError as exc:
            raise ValueError("node must be int, selector, or iterable thereof") from exc

    def _resolve_leaf_selection(self, node):
        source_nodes = self._normalize_node_input(node)
        leaf_order = list(self._rt.leaf_nodes)
        leaf_index = {leaf: i for i, leaf in enumerate(leaf_order)}
        leaf_set = set(leaf_order)
        selected = set()
        for selected_node in source_nodes:
            if selected_node not in self._rt.nodes:
                raise ValueError(f"Node {selected_node} not found in tree")
            if selected_node in leaf_set:
                selected.add(selected_node)
            else:
                selected.update(self._rt.subtree_leaves(selected_node))
        if not selected:
            raise ValueError("Selection resolves to no leaf nodes")
        ordered = [leaf for leaf in leaf_order if leaf in selected]
        indices = [leaf_index[leaf] for leaf in ordered]
        if indices != list(range(indices[0], indices[-1] + 1)):
            raise ValueError("Selection must be contiguous in left-to-right tree order")
        return ordered

    def _resolve_per_node_leaf_groups(self, node):
        source_nodes = self._normalize_node_input(node)
        leaf_set = set(self._rt.leaf_nodes)
        groups = []
        for selected_node in source_nodes:
            if selected_node not in self._rt.nodes:
                raise ValueError(f"Node {selected_node} not found in tree")
            if selected_node in leaf_set:
                groups.append((selected_node,))
            else:
                groups.append(tuple(self._rt.subtree_leaves(selected_node)))
        return groups

    def _apply_offset_take(self, leaves, offset=0, take=None):
        if offset < 0:
            raise ValueError("offset must be >= 0")
        if offset > len(leaves):
            raise ValueError("offset exceeds selection bounds")
        if take is None:
            result = leaves[offset:]
        else:
            if take <= 0:
                raise ValueError("take must be > 0")
            end = offset + take
            if end > len(leaves):
                raise ValueError("offset/take exceeds UC boundaries")
            result = leaves[offset:end]
        if not result:
            raise ValueError("Resolved span is empty")
        return tuple(result)

    def _ranges_overlap(self, left, right):
        return not (left[1] < right[0] or right[1] < left[0])

    def _selection_index_range(self, leaves):
        leaf_order = list(self._rt.leaf_nodes)
        leaf_index = {leaf: i for i, leaf in enumerate(leaf_order)}
        idx = [leaf_index[leaf] for leaf in leaves]
        return min(idx), max(idx)

    def _bind_field_keys(self):
        """Field keys that carry a Bind override anywhere in the tree.

        Memoized on the tree's structure version (Bind writes go through
        set_pfields/set_mfields, which bump it) — the all-nodes-x-keys
        scan used to run once per effective-tree build.
        """
        version = self._rt._structure_version
        cached = self.__dict__.get('_bind_keys_cache')
        if cached is not None and cached[0] == version:
            return cached[1]
        # Scans the raw payload, so it matches on STORAGE keys and reports
        # plain field NAMES -- its callers gate on names.
        keys = self._rt._param_layer.storage_keys()
        found = set()
        rx = self._rt._rx
        for node in self._rt.nodes:
            raw = rx[node]
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in keys and isinstance(v, Bind):
                        found.add(mfield_name(k) if is_mfield_storage_key(k) else k)
        if not self._rt._write_batch_depth:
            self.__dict__['_bind_keys_cache'] = (version, found)
        return found

    def _materialize_bound_values(self, pt_snapshot):
        """Replace Bind values in a PT snapshot with per-node resolved values.

        Converters/engines must never see a Bind, so snapshots carry only
        concrete values.
        """
        bind_keys = self._bind_field_keys()
        if not bind_keys:
            return
        pfield_keys = [k for k in self._rt.pfields if k in bind_keys]
        mfield_keys = [k for k in self._rt.mfields if k in bind_keys]
        # Written straight into the payload. ``set_pfields`` cascades: resolving
        # the rule at the root erased what a note below had of its own, and a
        # note marked 0.9 under a random rule sounded the rule (CAND-164).
        for node in self._rt.nodes:
            payload = pt_snapshot._rx[node]
            for key in pfield_keys:
                value = self._rt.get_pfield(node, key)
                if isinstance(value, Bind):
                    payload[key] = self._resolve_bound_value(node, key, value)
            for key in mfield_keys:
                value = self._rt.get_mfield(node, key)
                if isinstance(value, Bind):
                    payload[mfield_storage_key(key)] = self._resolve_bound_value(
                        node, key, value)
        pt_snapshot._param_layer._effective_cache = None
        pt_snapshot._invalidate_caches()

    def _slur_state_key(self):
        """A digest of slur MEMBERSHIP, shared by the two snapshot memos.

        DERIVED, never maintained -- and that is the whole point. The
        effective-PT snapshot used to key on
        ``(_next_slur_id, len(_slur_specs))``, which notices a membership
        change only when an id is minted or an arc appears or dies.
        SLUR-1's identity rule (an unsplit arc keeps the id ``apply_slur``
        returned) deliberately stopped minting on the commonest reshape,
        so one of those two signals went quiet -- NEW-42 filed that as a
        caution and it is load-bearing now. ``uc.events`` had NEITHER
        term, so a DataFrame read once before a slur was drawn was served
        forever afterwards and the slur columns never appeared: playback
        stayed correct while the inspection surface lied, which is the
        worse way round for a composer checking their work (EVENTS-1).

        Reading the membership itself cannot go stale. There is no counter
        for a future writer to forget to bump -- the failure mode behind
        this defect and behind PLUMB-1 alike -- and the cost is a tuple
        over the arcs, against a materialization of every event.
        """
        return tuple(sorted(
            (slur_id, tuple(spec['leaf_nodes']))
            for slur_id, spec in self._slur_specs.items()
        ))

    def _build_effective_parameter_tree(self, _fresh=False):
        """Effective PT snapshot (binds materialized, slur markers set).

        Internal callers share a snapshot memoized on (structure version,
        slur state, instrument version) — event iteration used to clone
        the whole tree per event context. ``_fresh=True`` (the public
        ``.pt`` property) always builds a new object, preserving its
        documented copy semantics for user mutation.
        """
        key = (self._rt._structure_version, self._slur_state_key(),
               getattr(self._rt._param_layer, '_instruments_version', 0))
        if not _fresh and not self._rt._write_batch_depth:
            cached = self.__dict__.get('_eff_pt_cache')
            if cached is not None and cached[0] == key:
                return cached[1]
        pt_snapshot = self._extract_parameter_tree()
        self._materialize_bound_values(pt_snapshot)
        for slur_id, slur_spec in self._slur_specs.items():
            leaves = list(slur_spec['leaf_nodes'])
            if not leaves:
                continue
            first, last = leaves[0], leaves[-1]
            for leaf in leaves:
                pt_snapshot.set_mfields(
                    leaf,
                    _slur_start=1 if leaf == first else 0,
                    _slur_end=1 if leaf == last else 0,
                    _slur_id=slur_id
                )
        if not _fresh and not self._rt._write_batch_depth:
            self.__dict__['_eff_pt_cache'] = (key, pt_snapshot)
        return pt_snapshot

    def _event_context(self):
        self._ensure_timing_cache()
        return self._build_effective_parameter_tree()

    def _make_node_proxy(self, node_id: int):
        self._ensure_timing_cache()
        return Parametron(node_id, self, self._rt)

    def _make_event(self, node_id: int, event_context=None, group=None):
        eval_pt = event_context if event_context is not None else self._build_effective_parameter_tree()
        return Parametron(node_id, self, eval_pt, group=group)

    @property
    def pt(self) -> ParameterTree:
        """
        Effective ParameterTree snapshot for the current UC state.
        
        Returns
        -------
        ParameterTree
            A copy of the parameter tree with UC overlays materialized for plotting
            and inspection (e.g., envelope-applied values and slur markers).
        """
        return self._build_effective_parameter_tree(_fresh=True)
    
    @property
    def pfields(self) -> list:
        """
        List of all available parameter field names.
        
        Returns
        -------
        list of str
            Sorted list of parameter field names
        """
        return self._rt.pfields
    
    @property
    def mfields(self) -> list:
        """
        List of all available meta field names.
        
        Returns
        -------
        list of str
            Sorted list of meta field names
        """
        return self._rt.mfields
    
    @staticmethod
    def _instrument_display(inst):
        if inst is None:
            return None
        if isinstance(inst, str):
            return inst
        if hasattr(inst, 'name') and inst.name not in (None, 'default'):
            return inst.name
        if hasattr(inst, 'defName'):
            return inst.defName
        return str(inst)

    @property
    def events(self):
        """
        Flattened event DataFrame for inspection.

        Columns (left to right):
        ``node_id``, ``start``, ``dur``, ``metric_dur``, ``instrument``,
        then one column per pfield key, then one column per mfield key.
        Rests are indicated by negative ``metric_dur``.  Pfield/mfield
        columns are the union across all events; missing keys are ``None``.

        The five structural columns (:data:`_UC_EVENT_COLUMNS`) are the
        guaranteed contract and always report the unit's own facts.  A
        pfield or mfield with one of those names is NOT appended -- the
        structural column wins, one warning names the shadowed field, and
        the field stays readable on the unit (``uc.get_pfield(node, key)``,
        ``uc.pt``, or the event objects from iterating the unit).  This
        matches what :attr:`~klotho.chronos.TemporalBlock.events` does with
        the same collision (BT-12).

        The names are NOT reserved, deliberately: ``dur`` is a real
        SynthDef control on bundled ``kl_kicktone``, and ``start`` is a
        plausible one on any hand-authored sampler, so refusing them would
        make legitimate instruments unusable.  The table's column namespace
        does not get to constrain the field namespace.

        Returns
        -------
        pandas.DataFrame
        """
        key = (self._rt._structure_version, self._bpm, self._beat,
               self._offset,
               getattr(self._rt._param_layer, '_instruments_version', 0),
               self._slur_state_key())
        cached = self.__dict__.get('_events_df_cache')
        in_batch = self._rt._write_batch_depth
        if cached is not None and cached[0] == key and not in_batch:
            return cached[1].copy()
        events = self._materialize_events()
        all_pf_keys: list[str] = []
        all_mf_keys: list[str] = []
        pf_seen: set[str] = set()
        mf_seen: set[str] = set()
        # Fields whose name collides with a structural column. Collected
        # rather than merged: the merge below used to be a plain
        # `row[k] = pf.get(k)` AFTER the structural keys were written, so a
        # field named `start` replaced the onset and a field named `dur`
        # replaced the duration -- a wrong number that looks entirely
        # plausible, on the surface Ryan inspects and the one lowering
        # reads from. Reachable with NO user field at all: bundled
        # `kl_kicktone` declares a `dur` control, `set_instrument`
        # registers every control a SynthDef declares, and the table then
        # showed that control's 0.6 default as the note's duration -- which
        # is not even what plays, since `_duration_inject_key` overwrites
        # `dur` with the slot duration on the way to the engine.
        shadowed: list[str] = []
        shadowed_seen: set[str] = set()

        def _register(k, seen, keys):
            if k in _UC_EVENT_COLUMNS:
                if k not in shadowed_seen:
                    shadowed_seen.add(k)
                    shadowed.append(k)
                return
            if k not in seen:
                seen.add(k)
                keys.append(k)

        rows = []
        for event in events:
            inst = self.get_instrument(event.node_id)
            pf = event.pfields
            mf = event.mfields
            for k in pf:
                _register(k, pf_seen, all_pf_keys)
            for k in mf:
                _register(k, mf_seen, all_mf_keys)
            rows.append((event, inst, pf, mf))

        if shadowed:
            warnings.warn(
                f"{sorted(shadowed)} name structural columns of events and "
                f"are not shown in the table: the unit's own node_id/start/"
                f"dur/metric_dur/instrument always win there. The field "
                f"itself is unaffected -- it still reaches the synth, and "
                f"you can read it with uc.get_pfield(node, key) / "
                f"uc.get_mfield(node, key) or on uc.pt. Rename it if you "
                f"want it in the table.",
                UserWarning,
                stacklevel=2,
            )

        # A name registered in BOTH namespaces is two independent values
        # (a synth control and an engine meta-field) and one column name.
        # Same shape of answer as the structural columns above: the
        # narrower, engine-owned side wins the column, one warning names
        # what it hid, and the hidden pfield stays readable on the unit.
        both = [k for k in all_pf_keys if k in mf_seen]
        if both:
            all_pf_keys = [k for k in all_pf_keys if k not in mf_seen]
            warnings.warn(
                f"{sorted(both)} name both a pfield and an mfield of this "
                f"unit; the table shows the mfield. They are separate "
                f"values -- read the pfield with uc.get_pfield(node, key), "
                f"and it still reaches the synth.",
                UserWarning,
                stacklevel=2,
            )

        data = []
        for event, inst, pf, mf in rows:
            row = {
                'node_id': event.node_id,
                'start': event.start,
                'dur': event.duration,
                'metric_dur': event.metric_duration,
                'instrument': self._instrument_display(inst),
            }
            for k in all_pf_keys:
                row[k] = pf.get(k)
            for k in all_mf_keys:
                row[k] = mf.get(k)
            data.append(row)

        df = pd.DataFrame(data, index=range(len(rows)))
        if not in_batch:
            self.__dict__['_events_df_cache'] = (key, df)
            return df.copy()
        return df
    
    def _distribute_to_targets(self, targets, fields, include_rests, setter='pfields'):
        if not include_rests:
            targets = [n for n in targets
                       if self._rt[n].get('proportion', 1) >= 0]

        total = len(targets)
        # Decided before the loop, so a refused callable is refused before
        # any target is written.
        plans = {k: _context_call_plan(v) for k, v in fields.items()
                 if callable(v) and not isinstance(v, Pattern)}
        # batch_writes coalesces cache invalidation across the loop; the
        # incremental effective-cache patch in ParameterLayer keeps a write
        # to target i visible to target i+1's DistributionContext
        with self._rt.batch_writes():
            for i, n in enumerate(targets):
                ctx = _build_pfield_context(
                    self, n, i, total,
                    is_rest=self._rt[n].get('proportion', 1) < 0
                )
                resolved = {}
                for k, v in fields.items():
                    if k in plans:
                        resolved[k] = _call_distributed(v, plans[k], ctx)
                    elif isinstance(v, Pattern):
                        val = next(v)
                        if val is not None:
                            resolved[k] = val
                if resolved:
                    if setter == 'pfields':
                        resolved = {k: _coerce_set_pfield_value(k, v)
                                    for k, v in resolved.items()}
                        self._rt.set_pfields(n, **resolved)
                    else:
                        self._rt.set_mfields(n, **resolved)

    def set_pfields(self, node, include_rests=False, **kwargs) -> None:
        """
        Set parameter field values for target node(s).
        
        Parameters
        ----------
        node : int or list/tuple/set of int
            Target node(s). Single node: value evaluated once, set on that node,
            PT inheritance cascades. List of nodes: value evaluated once per node.
        include_rests : bool, default=False
            When True, rest nodes are included during callable/Pattern distribution.
        **kwargs
            Parameter field names and values. Value types:

            - Scalar: set directly on target node(s) (includes tuples, or any non-callable/non-Pattern value)
            - Callable: evaluated once per target node. It receives the
              node's DistributionContext if it has a positional parameter
              without a default (``lambda c: ...``, ``lambda c, ch=ch: ...``),
              or takes ``*args`` and has no defaulted positional parameter;
              otherwise it is called with no arguments (``lambda ch=ch: ...``,
              an uncalled ``rng.random``). A callable that this call cannot
              bind (``lambda i, n: ...``), or one with a defaulted positional
              parameter and ``*args``, raises TypeError before it is called
              on any node.
            - Pattern: next() called once per target node
            - Bind: stored as-is; the wrapped callable re-evaluates per
              reading node (descendants created later included)
        """
        targets = self._coerce_node_targets(node)
        self._invalidate_bind_memo_subtree(targets, kwargs.keys())

        distributable_fields = {k: v for k, v in kwargs.items()
                               if _is_per_note(v)}
        static_fields = {k: _coerce_set_pfield_value(k, v)
                        for k, v in kwargs.items()
                        if k not in distributable_fields}

        if static_fields:
            with self._rt.batch_writes():
                for n in targets:
                    self._rt.set_pfields(n, **static_fields)

        if distributable_fields:
            self._distribute_to_targets(targets, distributable_fields, include_rests, setter='pfields')

        # Choosing another member of a Kit is a change of instrument.
        if getattr(self, '_control_envelopes', None) and any(
                isinstance(inst, Kit) and inst.selector in kwargs
                for inst in self._rt._param_layer._node_instruments.values()):
            self._report_missing_controls_under(targets)

    def set_mfields(self, node, include_rests=False, **kwargs) -> None:
        """
        Set meta field values for target node(s).

        Meta fields are a namespace of their own: setting ``group`` here
        sets the ROUTING group and never touches a synth control of the
        same name (and vice versa in :meth:`set_pfields`).

        Parameters
        ----------
        node : int or list/tuple/set of int
            Target node(s). Same scoping rules as set_pfields.
        include_rests : bool, default=False
            When True, rest nodes are included during callable/Pattern distribution.
        **kwargs
            Meta field names and values. Value types:
            - Scalar: set directly on target node(s)
            - Callable: evaluated once per target node. It receives the
              node's DistributionContext if it has a positional parameter
              without a default (``lambda c: ...``, ``lambda c, ch=ch: ...``),
              or takes ``*args`` and has no defaulted positional parameter;
              otherwise it is called with no arguments (``lambda ch=ch: ...``,
              an uncalled ``rng.random``). A callable that this call cannot
              bind (``lambda i, n: ...``), or one with a defaulted positional
              parameter and ``*args``, raises TypeError before it is called
              on any node.
            - Pattern: next() called once per target node
            - Bind: stored as-is; re-evaluates per reading node
            - Chord, Scale or another pitch collection: stored as a value
        """
        targets = self._coerce_node_targets(node)
        self._invalidate_bind_memo_subtree(targets, kwargs.keys())

        distributable_fields = {k: v for k, v in kwargs.items() if _is_per_note(v)}
        static_fields = {k: v for k, v in kwargs.items()
                        if k not in distributable_fields}

        with self._rt._instrument_announcements_held():
            if static_fields:
                with self._rt.batch_writes():
                    for n in targets:
                        self._rt.set_mfields(n, **static_fields)

            if distributable_fields:
                self._distribute_to_targets(targets, distributable_fields, include_rests, setter='mfields')
        if 'group' in kwargs or 'speaker' in kwargs:
            # ``group`` is half of the overlay identity (ruling six: the
            # scheduler re-points the out bus by group), so changing it is an
            # instrument change for an overlay's purposes and gets the same
            # treatment ``set_instrument`` gets. ``speaker`` is the same
            # identity one level finer -- it moves the voice to a different
            # physical loudspeaker -- so it re-splits for the same reason.
            #
            # This is ``Score.track``'s own documented per-leaf routing
            # idiom, so it is not an exotic door. Measured before this line:
            # re-routing one slurred leaf to another track left ONE arc
            # spanning both, and the lowering silently played that leaf
            # through the slur head's synth on the head's track -- the
            # routing the caller asked for did not happen and nothing said
            # so, while ``_same_overlay_instrument`` already answered False
            # for the pair.
            self._resplit_overlays_at_instrument_changes()
            self._report_missing_controls(set())

    def _bake_envelope(self, span, envelope, pfields_list, endpoint,
                       curve_window, env_id, only=None):
        """Sample the envelope at each note's onset and write it there.

        The curve is stretched over ``span``. The sounding leaves in it are
        written, or, on a rebake, exactly the ``(leaf, pfield)`` pairs listed in
        ``only``: the notes the envelope still owns. ``env_id`` signs each
        value.
        """
        # timing reads go straight to the (offset-free) cache with the
        # offset added exactly as the Chronon accessors do — each
        # self.nodes[n][...] read used to allocate a proxy and re-check
        # the timing cache three times per leaf
        self._ensure_timing_cache()
        rx = self._rt._rx
        times = self._real_times
        offset = self._offset
        if only is None:
            span = [n for n in span
                    if rx.get_node_data(n).get('proportion', 1) >= 0]
            only = [(n, pfield) for n in span for pfield in pfields_list]
            if len(span) == 1 and not endpoint:
                warnings.warn(
                    "apply_envelope: endpoint=False with a single sounding leaf "
                    "collapses envelope duration to 0; falling back to endpoint=True",
                    RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
                )
        if len(span) == 1:
            endpoint = True
        start_time = min(times[n]['real_onset'] + offset for n in span)
        if endpoint:
            end_time = max(times[n]['real_onset'] + offset + abs(times[n]['real_duration'])
                           for n in span)
        else:
            end_time = max(times[n]['real_onset'] + offset for n in span)
        duration = end_time - start_time
        # ``curve_window`` is the slice of the WHOLE curve these leaves
        # carry, as fractions of its normalised time. It is what makes a
        # split envelope keep its values (Ryan's ruling): each half stretches
        # the FULL curve so that its own window lands on its own leaves, then
        # samples only inside that window -- so a crescendo drawn under a
        # phrase still ramps continuously across a split, and only the
        # bookkeeping changed. Without it each half re-runs the whole curve
        # over its own sub-span, which measured [0.1, 0.3, 0.5, 0.7] turning
        # into [0.1, 0.5, 0.1, 0.5]: two hairpins where the composer drew
        # one.
        #
        # ``None`` means the whole curve, and then every line below is
        # arithmetically what it was before this parameter existed.
        window_start, window_end = curve_window or (0.0, 1.0)
        window = window_end - window_start
        if window <= 0:
            # A run one leaf wide has zero width -- ``endpoint=False`` makes
            # this ordinary. Falling back to the WHOLE curve threw away the
            # window's position as well as its width, so every such run baked
            # at the curve's first value: measured, a four-note crescendo
            # split across four instruments came out [0.0, 0.0, 0.0, 0.0],
            # entirely silent. Keep the position; borrow only the width.
            window = 1.0
        full_duration = duration / window
        raw_total = sum(envelope.times)
        scaled_envelope = Envelope(
            values=envelope.values,
            times=envelope.times,
            curve=envelope.curve,
            warp=envelope.warp,
            time_scale=full_duration / raw_total if raw_total > 0 else 1.0
        )
        window_offset = window_start * scaled_envelope.total_time
        written = {}
        for node, pfield in only:
            written.setdefault(node, []).append(pfield)
        layer = self._rt._param_layer
        with self._rt.batch_writes():
            for node, names in written.items():
                event_time = times[node]['real_onset'] + offset
                relative_time = max(0, min(window_offset + event_time - start_time,
                                           scaled_envelope.total_time))
                try:
                    env_value = scaled_envelope.at_time(relative_time)
                except ValueError:
                    env_value = scaled_envelope.values[0] if relative_time <= 0 else scaled_envelope.values[-1]
                value = EnvelopeValue(env_value, env_id)
                raw = rx.get_node_data(node)
                fresh = []
                for pfield in names:
                    old = raw.get(pfield)
                    if self._wrote(env_id, old):
                        if old == value:
                            continue
                    else:
                        self._note_authorship(node, (pfield,), False, env_id)
                    fresh.append(pfield)
                if fresh:
                    self._invalidate_bind_memo_subtree([node], fresh)
                    layer._write_pfields(self._rt, node,
                                         dict.fromkeys(fresh, value))

    def _envelopes(self):
        """Every live envelope as ``(store, id, descriptor)``, both modes."""
        return [(store, env_id, desc)
                for store in (self._control_envelopes, self._baked_envelopes)
                for env_id, desc in store.items()]

    # Who wrote a note's value last. Two facts settle it, and both are
    # RECORDED when they happen, never worked out afterwards:
    #
    # * a value an envelope wrote is an ``EnvelopeValue`` carrying its id;
    # * every other author who comes after an envelope is entered in that
    #   envelope's ``yields``: a write or a clearing by hand, on a note or
    #   above it (``_note_authorship``, called by the parameter layer), and
    #   another envelope drawn over it.

    def _new_envelope_record(self, pfields, governed, edges=()):
        """The private half of an envelope.

        ``yields``: ``(node, pfield)`` pairs that have had a later author;
        nothing at or under such a node is the envelope's any more.
        ``cover``: the leaves it governed, rests included, when it was last
        read, and every node above them. A value on one of these was there
        before the envelope, or it would be in ``yields``.
        ``edges``: leaves that were silent before the first note or after
        the last when it was drawn, and so lie outside its range.
        ``handle``: for a part cut off after the drawing, the handle the
        composer holds: the one the whole envelope was given.
        ``lacks``: ``{(pfield, SynthDef): leaves}``, the gaps the composer has
        been told of (control envelopes only).
        """
        return {'pfields': frozenset(pfields), 'yields': set(),
                'cover': self._with_ancestors(governed),
                'edges': frozenset(edges), 'lacks': {}}

    @staticmethod
    def _wrote(env_id, value):
        return type(value) is EnvelopeValue and value.env_id == env_id

    def _note_authorship(self, node, names, below, env_id=None):
        """An author other than envelope ``env_id`` wrote or cleared *names*
        at *node*.

        A write above the notes holds for them as long as they stand under
        it: taken out from there, they are the envelope's again. ``below``
        says that it touched the notes themselves: cleared ones stay clear.
        """
        nodes = None
        for other, record in self._envelope_records.items():
            shared = record['pfields'].intersection(names)
            if other == env_id or not shared:
                continue
            if nodes is None:
                nodes = ({node, *self._rt.subtree_leaves(node)} if below
                         else {node})
            record['yields'].update((n, p) for n in nodes for p in shared)

    def _drawn_as(self, env_id):
        """The handle ``apply_envelope`` returned for envelope *env_id*."""
        return self._envelope_records[env_id].get('handle', env_id)

    def _envelope_takes(self, env_id, leaf, pfield):
        """Whether *pfield* on *leaf*, a note under the envelope, is its to write.

        Last author wins, and re-reading the same curve after an edit is not
        authoring (ruling R89). A note new under the envelope takes the curve
        unless it has a value of its own, or stands under a later author.
        A value on a group that held none of the envelope's notes before came
        along with the group, so it is the group's own.
        """
        rx = self._rt._rx
        record = self._envelope_records[env_id]
        yields = record['yields']
        data = rx.get_node_data(leaf)
        if pfield in data:
            if self._wrote(env_id, data[pfield]):
                return True
            # Entered, so that notes this one grows know whose it is.
            yields.add((leaf, pfield))
            return False
        node = leaf
        while node is not None:
            if (node, pfield) in yields:
                return False
            if pfield in rx.get_node_data(node):
                if node in record['cover']:
                    return True
                yields.add((node, pfield))
                return False
            node = self._rt.parent(node)
        return True

    def _awaiting_envelopes(self, leaf):
        """The pfields a silent note will take from an envelope over it once
        it sounds, so that a value it merely inherits is not its own."""
        if self._rt[leaf].get('proportion', 1) >= 0:
            return set()
        raw = self._rt._rx.get_node_data(leaf)
        above = [leaf, *self._rt.ancestors(leaf)]
        awaited = set()
        for _, env_id, desc in self._envelopes():
            yields = self._envelope_records[env_id]['yields']
            free = [p for p in desc["pfields"] if p not in raw
                    and not any((n, p) in yields for n in above)]
            if free and leaf in self._governed_leaves(desc):
                awaited.update(free)
        return awaited

    def _push_envelope_values_down(self):
        """A note that grew children hands them the value an envelope wrote.

        A group holds no envelope's value: left there it would outlive the
        envelope and reach notes the envelope never covered. What an envelope
        since destroyed by an edit left behind is an ordinary number.
        """
        if not self._next_envelope_id:
            return
        rt, layer = self._rt, self._rt._param_layer
        for node in list(rt.nodes):
            raw = rt._rx[node]
            signed = [k for k, v in raw.items() if type(v) is EnvelopeValue]
            if not signed:
                continue
            for pfield in signed:
                if raw[pfield].env_id not in self._envelope_records:
                    raw[pfield] = float(raw[pfield])
                    layer._effective_cache = None
            children = list(rt.successors(node))
            if not children:
                continue
            for pfield in signed:
                if type(raw[pfield]) is not EnvelopeValue:
                    continue
                stack = list(children)
                while stack:
                    child = stack.pop()
                    if pfield in rt._rx[child]:
                        continue
                    below = list(rt.successors(child))
                    if below:
                        stack.extend(below)
                    else:
                        layer._write_pfields(rt, child, {pfield: raw[pfield]})
                layer._pop_storage_keys(rt, node, [pfield])

    def _governed_leaves(self, desc):
        """Every leaf under the envelope, rests included."""
        if desc["leaf_subset"] is None:
            return (list(self._rt.subtree_leaves(desc["anchor_node"]))
                    if desc["anchor_node"] in self._rt else [])
        return [n for n in desc["leaf_subset"]
                if n in self._rt and not self._rt.out_degree(n)]

    def _envelope_reach(self, env_id, desc):
        """``(governed, span)``: the leaves the envelope answers for, and the
        ones its curve is stretched over.

        A baked envelope answers for its rests too, and they count in its
        range: silencing a note must not bend the curve under the others
        (ruling R91). A control envelope lets go of a note that is silenced.
        """
        if env_id not in self._baked_envelopes:
            sounding = self._resolve_control_envelope_leaves(desc)
            return sounding, sounding
        governed = self._governed_leaves(desc)
        edges = self._envelope_records[env_id]['edges']
        return governed, [n for n in governed if n not in edges] or governed

    def _resolve_control_envelope_leaves(self, desc):
        anchor = desc["anchor_node"]
        if anchor not in self._rt:
            return []
        leaf_subset = desc["leaf_subset"]
        if leaf_subset is None:
            candidates = list(self._rt.subtree_leaves(anchor))
        else:
            current_leaves = set(self._rt.leaf_nodes)
            candidates = [n for n in leaf_subset if n in current_leaves]
        return [n for n in candidates if self._rt[n].get('proportion', 1) >= 0]

    @staticmethod
    def _leaf_subset_contains(leaf_subset, value):
        return value in leaf_subset

    @staticmethod
    def _leaf_subset_intersects(leaf_subset, other):
        other_set = other if isinstance(other, (set, frozenset)) else set(other)
        return any(n in other_set for n in leaf_subset)

    @staticmethod
    def _leaf_subset_subtract(leaf_subset, other):
        other_set = other if isinstance(other, (set, frozenset)) else set(other)
        return tuple(n for n in leaf_subset if n not in other_set)

    @staticmethod
    def _leaf_subset_union(leaf_subset, other):
        seen = set(leaf_subset)
        extras = tuple(n for n in other if n not in seen)
        return tuple(leaf_subset) + extras

    def _resolve_control_envelope_time_span(self, desc, sounding=None):
        if sounding is None:
            sounding = self._resolve_control_envelope_leaves(desc)
        if not sounding:
            return (0.0, 0.0)
        self._ensure_timing_cache()
        times = self._real_times
        offset = self._offset
        start = min(times[n]['real_onset'] + offset for n in sounding)
        if desc["endpoint"]:
            end = max(times[n]['real_onset'] + offset + abs(times[n]['real_duration'])
                      for n in sounding)
        else:
            end = max(times[n]['real_onset'] + offset for n in sounding)
        return (start, end)

    def _resolved_envelope_leaf_set(self, env_id, desc):
        """Resolved leaf set for a control envelope, memoized on the tree's
        structure version plus the descriptor fields that define the
        resolution (anchor + leaf_subset, both replaced — never mutated —
        on healing). Kills the O(envelopes^2 x leaves) re-resolution in
        _check_envelope_overlap."""
        memo = getattr(self, '_envelope_leafset_memo', None)
        if memo is None:
            memo = self._envelope_leafset_memo = {}
        key = (self._rt._structure_version,
               desc["anchor_node"], desc["leaf_subset"])
        hit = memo.get(env_id)
        if hit is not None and hit[0] == key:
            return hit[1]
        leaves = set(self._resolve_control_envelope_leaves(desc))
        memo[env_id] = (key, leaves)
        return leaves

    def _check_envelope_overlap(self, new_pfields, new_leaves):
        new_pf_set = set(new_pfields)
        new_leaf_set = set(new_leaves)
        for env_id, desc in self._control_envelopes.items():
            shared_pf = new_pf_set.intersection(desc["pfields"])
            if not shared_pf:
                continue
            existing_leaves = self._resolved_envelope_leaf_set(env_id, desc)
            # A note cleared or written over since is free to be drawn on,
            # unless a slur holds it on one synth with notes that are not:
            # two signals would then drive the same control of that synth.
            rx = self._rt._rx
            slurred = {n: spec['leaf_nodes'] for spec in self._slur_specs.values()
                       for n in spec['leaf_nodes']}
            shared_leaves = {
                n for n in new_leaf_set.intersection(existing_leaves)
                if any(self._wrote(env_id, rx.get_node_data(m).get(p))
                       for m in slurred.get(n, (n,)) for p in shared_pf)}
            if shared_leaves:
                raise ValueError(
                    "Overlapping control envelopes on the same pfield "
                    f"(pfields={sorted(shared_pf)}, "
                    f"shared_leaves={sorted(shared_leaves)}, "
                    f"existing_pfields={sorted(desc['pfields'])})"
                )

    def _control_envelope_timing(self, leaves, span_leaves=None, endpoint=True):
        """The span's own RELATIVE geometry, as a comparable signature.

        ``baked_leaves`` answers *which* leaves the stored values were computed
        for; this answers *how they were laid out*. The two are independent, and
        until AUD-9 only the first was checked -- so ``scale``, which reweights
        events while leaving the leaf set identical, read as "nothing changed"
        and an envelope kept values sampled at onsets that no longer existed.

        **It is normalised to the span, and that is the load-bearing part.** An
        absolute signature was tried first and it re-created the regression
        ``784a3b5`` fixed: an ``insert_child`` at the top of the bar shifts and
        rescales every onset in the envelope's span, so absolute numbers move and
        the gate fired on an edit that had touched nothing the envelope covers --
        reverting the composer's own later ``set_pfields`` and flattening a stored
        ``Bind`` to the float it happened to evaluate to. A baked value depends
        only on where its leaf sits WITHIN the span, exactly as
        :meth:`_bake_envelope` computes it, so a uniform shift or a uniform tempo
        change must read as unchanged and only a change in relative layout must
        read as stale.

        ``span_leaves`` is the span to normalise AGAINST, and it is what makes
        the signature usable on a SPLIT envelope (AF35-4). A split descriptor
        covers one instrument run, but what its baked values depend on is where
        that run sits inside the WHOLE envelope -- so normalising a run against
        itself discards the only thing that can go stale. One leaf is the
        extreme case and the one that was measured: a single-leaf run normalised
        against itself is the constant ``((0.0, 1.0),)`` whatever its onset and
        duration, so the gate compared a constant against itself, could never
        fire, and the half stayed frozen at its pre-edit values through every
        structural edit. Defaults to ``leaves``, which is the whole span exactly
        when the envelope is unsplit.

        ``endpoint`` must be the DESCRIPTOR'S, because it decides where the span
        ends and therefore what "the same layout" means. ``_curve_windows`` ends
        the span at the last ONSET when ``endpoint`` is false and at the last
        RELEASE when it is true; this used to end it at the last release always.
        The two disagreeing is not cosmetic: under ``endpoint=False`` a change to
        the final onset moved the windows and left this signature identical, so a
        sibling's rebake refreshed a member's published window while the gate
        declined to rebake its values -- the right numbers in ``uc.events`` and
        the wrong ramp in the audio, which is the exact divergence ``AF35-43``
        was filed for.

        Returns ``None`` when the geometry cannot be read -- a leaf without a
        metric layer, which happens mid-mutation, or a degenerate zero-width
        span. ``None`` means *unknown*, and the gate treats unknown as "no timing
        signal" rather than as a change, so a half-built tree cannot force a
        rebake that would die inside ``_compute_timing_cache``.
        """
        leaves = tuple(leaves)
        if not leaves:
            return ()
        span = tuple(span_leaves) if span_leaves is not None else leaves
        if not span:
            return None
        try:
            self._ensure_timing_cache()
            times = self._real_times
        except Exception:
            return None
        rows = []
        for n in leaves:
            entry = times.get(n)
            if entry is None:
                return None
            rows.append((float(entry['real_onset']),
                         abs(float(entry['real_duration']))))
        span_rows = rows if span == leaves else []
        if not span_rows:
            for n in span:
                entry = times.get(n)
                if entry is None:
                    return None
                span_rows.append((float(entry['real_onset']),
                                  abs(float(entry['real_duration']))))
        start = min(o for o, _ in span_rows)
        # ``endpoint=False`` with a span one leaf wide has zero width, and
        # ``_bake_envelope`` falls back to the whole note in exactly that case;
        # mirror it rather than answering "unknown", which would silently
        # disable the gate.
        end = (max(o + d for o, d in span_rows) if endpoint
               else max(o for o, _ in span_rows))
        if end - start <= 0:
            end = max(o + d for o, d in span_rows)
        width = end - start
        if width <= 0:
            return None
        # Rounded because these are floats reached by division; a uniform shift
        # must compare EQUAL, and exact float equality would not survive it.
        return tuple((round((o - start) / width, 9), round(d / width, 9))
                     for o, d in rows)

    def _split_group_members(self, desc):
        """The live descriptors that came from the same ``apply_envelope`` call.

        An envelope that crosses an instrument change is stored as one
        descriptor per run, each carrying its own slice of the whole curve
        (``curve_window``). Those slices are only meaningful TOGETHER: run *k*
        stretches the full curve so that its window lands on its own leaves, so
        every run's window is a statement about where it sits inside the whole
        span. ``split_group`` is what lets a run find the rest of that span
        after the fact -- without it a descriptor knows its own leaves and
        nothing else, which is why both the staleness signature and the window
        were computed against the run alone and went stale silently (AF35-4).

        Returns ``[(descriptor, leaves), ...]`` in curve order, or ``None`` when
        the descriptor is unsplit or the geometry cannot be read -- mid-mutation
        a leaf may have no metric layer yet, and ``None`` keeps every caller on
        its pre-split behaviour rather than guessing.

        A member removed on its own through :meth:`remove_envelope`, or emptied
        by resting its every leaf, leaves the group covering less than the
        original span. The survivors are then re-sloped across what remains --
        **at every group size, including one survivor**, which is the whole
        reason the bail below is on an empty list rather than on "fewer than
        two". The documented round trip removes the whole group at once
        (``apply_envelope`` returns the list for exactly that reason), so this is
        the undocumented edge; ``AF35-44`` carries the musical question of what a
        partial removal should mean, and until it is answered this at least
        answers it the same way every time.
        """
        group = desc.get("split_group")
        if group is None:
            return None
        cache = getattr(self, '_split_group_cache', None)
        if cache is not None and group in cache:
            return cache[group]
        members = [d for d in self._control_envelopes.values()
                   if d.get("split_group") == group]
        if not members:
            if cache is not None:
                cache[group] = None
            return None
        try:
            self._ensure_timing_cache()
            times = self._real_times
        except Exception:
            return None
        rows = []
        for d in members:
            leaves = tuple(self._resolve_control_envelope_leaves(d))
            if not leaves:
                # A run whose every leaf is now a rest resolves to nothing. It
                # has no notes to control, so it contributes no window -- but it
                # is NOT a reason to give up on the group. Bailing on the
                # weakest member re-froze every other member, whose geometry was
                # perfectly readable: resting one leaf undid this whole fix.
                continue
            if any(times.get(n) is None for n in leaves):
                # unreadable geometry IS a reason to stop: mid-mutation a leaf
                # has no metric layer and every window computed here would be
                # nonsense.
                return None
            rows.append((min(float(times[n]['real_onset']) for n in leaves),
                         d, leaves))
        if not rows:
            return None
        # ONE readable member is still a group, and this is deliberate. Stopping
        # at "fewer than two" left the last survivor holding the partial window
        # it had been cut to -- so it baked a SLICE of the curve where the same
        # envelope cut into three runs re-slopes its survivors across the whole
        # of it. One musical question answered two ways by how many runs the
        # envelope happened to be cut into. The live members always tile the
        # full curve now, whatever their number.
        #
        # WHICH answer is right -- does deleting the tail of a hairpin shorten
        # the hairpin, or silence its last third? -- is ``AF35-44`` and is
        # Ryan's. This pins the behaviour that already shipped for three or more
        # onto every size, so a ruling either way moves them together instead of
        # having to find this corner separately.
        rows.sort(key=lambda r: r[0])
        result = [(d, leaves) for _, d, leaves in rows]
        if cache is not None:
            cache[group] = result
        return result

    @contextmanager
    def _split_group_pass(self):
        """Resolve each split group's members once for the whole pass.

        The rebake gate asks every descriptor whether its timing moved, and each
        question used to re-resolve every member of that descriptor's group: with
        n descriptors, O(n^2) resolves per announcement, which the tree door then
        pays once per binding. Measured before this: 16,768 resolves for one
        announcement over 128 descriptors, 84% of the call.

        Safe for the gate and the flush because neither adds or removes a
        descriptor, and because a rebake writes pfields only -- the flush's own
        docstring records that timings are provably unchanged across the
        ``_structure_version`` bump a rebake causes. It is deliberately NOT held
        across a split, which does churn descriptors.
        """
        outermost = getattr(self, '_split_group_cache', None) is None
        if outermost:
            self._split_group_cache = {}
            self._split_group_refreshed = set()
        try:
            yield
        finally:
            if outermost:
                self._split_group_cache = None
                self._split_group_refreshed = None

    def _split_group_span(self, desc):
        """The whole envelope's live leaves, for a descriptor that is one run.

        ``None`` for an unsplit descriptor, whose own leaves already ARE the
        whole span. Side-effect free: the rebake gate reads it.
        """
        members = self._split_group_members(desc)
        if members is None:
            return None
        return [n for _, leaves in members for n in leaves]

    def _refresh_split_windows(self, desc):
        """Recompute the whole group's curve windows against today's geometry.

        The windows were computed once, at the split, and then never again --
        so after any structural edit each half sampled a slice of the curve
        that no longer matched where its leaves had moved to. That reached two
        surfaces: the baked pfields (``uc.events``) and, through
        :meth:`resolved_control_envelopes`, the control-bus automation that
        actually makes the sound.

        Returns the group's whole span for the signature to normalise against,
        or ``None`` when there is no group or the geometry is unreadable.
        """
        members = self._split_group_members(desc)
        if members is None:
            return None
        runs = [leaves for _, leaves in members]
        # Once per group per pass. The windows are a property of the GROUP, so
        # recomputing them for every pending member is the same answer n times:
        # measured, that was the whole of the remaining quadratic in a
        # structural edit (116 ms for one ``scale`` over 256 runs).
        done = getattr(self, '_split_group_refreshed', None)
        group = desc.get("split_group")
        if done is not None and group in done:
            return [n for run in runs for n in run]
        try:
            windows = self._curve_windows(runs, desc["endpoint"])
        except Exception:
            return None
        for (d, _), window in zip(members, windows):
            d["curve_window"] = window
        if done is not None:
            done.add(group)
        return [n for run in runs for n in run]

    def _rebake_envelope(self, env_id, desc):
        # The window has to be brought up to date BEFORE the bake reads it.
        # A split descriptor's window is its position inside the whole span,
        # and a structural edit is exactly the thing that moves it.
        group_span = self._refresh_split_windows(desc)
        governed, span = self._envelope_reach(env_id, desc)
        record = self._envelope_records[env_id]
        rx = self._rt._rx
        owned = []
        for leaf in governed:
            data = rx.get_node_data(leaf)
            for pfield in desc["pfields"]:
                if self._wrote(env_id, data.get(pfield)):
                    owned.append((leaf, pfield))
                elif (data.get('proportion', 1) >= 0
                        and self._envelope_takes(env_id, leaf, pfield)):
                    owned.append((leaf, pfield))
        if owned:
            # ``curve_window`` must ride through, or the first structural
            # edit after a split undoes the split's own value preservation
            # and each half restarts the gesture.
            self._bake_envelope(span, desc["envelope"], desc["pfields"],
                                desc["endpoint"], desc.get("curve_window"),
                                env_id, owned)
        # A rest is not written, but whose its value is gets settled now: one
        # that came with a group moved in is the group's own.
        under = self._governed_leaves(desc)
        for leaf in under:
            if rx.get_node_data(leaf).get('proportion', 1) < 0:
                for pfield in desc["pfields"]:
                    self._envelope_takes(env_id, leaf, pfield)
        record['cover'] = self._with_ancestors(under)
        desc["baked_leaves"] = tuple(governed)
        desc["baked_timing"] = self._control_envelope_timing(
            span, group_span, desc["endpoint"])

    def _with_ancestors(self, nodes):
        found = set()
        for node in nodes:
            while node is not None and node not in found:
                found.add(node)
                node = self._rt.parent(node)
        return found

    def _envelope_anchor(self, selected):
        """``(anchor node, leaf subset)`` for a selection of leaves; the
        subset is ``None`` when it is every leaf under the anchor."""
        anchor_node = selected[0]
        for n in selected[1:]:
            anchor_node = self._rt.lowest_common_ancestor(anchor_node, n)
        all_anchor_leaves = set(self._rt.subtree_leaves(anchor_node))
        return anchor_node, (None if set(selected) == all_anchor_leaves
                             else tuple(selected))

    def _record_baked_envelope(self, selected, envelope, pfields_list, endpoint):
        """Write the curve into the notes and remember that it governs them.

        One descriptor whatever the instruments: a control envelope is cut at
        an instrument change to keep its messages on one bus, and a baked one
        sends none.
        """
        sounding = [n for n in selected if self._rt[n].get('proportion', 1) >= 0]
        if not sounding:
            warnings.warn(
                "apply_envelope: selection resolves to no sounding leaves; envelope not applied",
                RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
            )
            return None
        env_id = self._next_envelope_id
        self._next_envelope_id += 1
        first, last = selected.index(sounding[0]), selected.index(sounding[-1])
        # Read before the bake, whose writes put the timing cache out of date.
        timing = self._control_envelope_timing(
            selected[first:last + 1], None, endpoint)
        self._bake_envelope(selected, envelope, pfields_list, endpoint,
                            None, env_id)
        self._draw_over_envelopes(pfields_list, selected)
        anchor_node, leaf_subset = self._envelope_anchor(selected)
        self._baked_envelopes[env_id] = {
            "envelope": envelope,
            "pfields": list(pfields_list),
            "endpoint": endpoint,
            "anchor_node": anchor_node,
            "leaf_subset": leaf_subset,
            "baked_leaves": tuple(selected),
            "baked_timing": timing,
            "curve_window": (0.0, 1.0),
        }
        self._envelope_records[env_id] = self._new_envelope_record(
            pfields_list, selected, selected[:first] + selected[last + 1:])
        return env_id

    def _draw_over_envelopes(self, pfields_list, selected):
        """Take the notes a new envelope covers away from the older ones.

        A rest under the new curve is not written, but the older value it held
        goes, as a sounding note's does: woken, it takes the curve. A baked envelope covered whole is forgotten: it has no
        note left and can get none back, and drawing again and again, as one
        does in a notebook cell, must not pile envelopes up.
        """
        layer = self._rt._param_layer
        for leaf in selected:
            data = self._rt._rx.get_node_data(leaf)
            if data.get('proportion', 1) >= 0:
                continue
            stale = [p for p in pfields_list if p in data]
            if stale:
                layer._pop_storage_keys(self._rt, leaf, stale)
            self._note_authorship(leaf, pfields_list, False)
        covered, names = set(selected), set(pfields_list)
        for env_id, desc in list(self._baked_envelopes.items()):
            if (names.issuperset(desc["pfields"])
                    and not covered.isdisjoint(self._envelope_records[env_id]['cover'])
                    and covered.issuperset(self._governed_leaves(desc))):
                del self._baked_envelopes[env_id]
                del self._envelope_records[env_id]
                self._overdrawn_envelopes.add(env_id)

    # --- a control envelope needs the control on every instrument under it ---
    #
    # Ruling R87: it may span an instrument change "so long as the same
    # parameter exists in each instrument within the envelope". Broken while
    # the envelope is DRAWN, that is most likely a wrong name or a wrong
    # passage, and is refused. Broken by a later edit it is orchestration,
    # which an overlay adapts to: the edit stands and the composer is told.

    def _sounding_defs(self, leaf):
        """The SynthDef names *leaf* sounds on, resolved as lowering does.

        One name, or one per voice for a Kit given a tuple of members; the
        default synth for a note without an instrument. A slur is one synth
        held from its first note, so *leaf* is that note (``_slur_heads``),
        whatever Kit members the later ones name. Reading must not
        change the music, so a Kit whose selector is a :class:`Bind` not
        drawn yet gives none: drawing it here would hand out the composer's
        random numbers in another order. That holds for ``Bind.index`` too,
        since evaluating one draws every other Bind on the note.
        """
        from klotho.utils.playback._sc_assembly import _resolve_event_synth
        from klotho.utils.playback.supersonic.converters import (
            DEFAULT_COMPOSITION_SYNTH)
        inst = self._rt.get_instrument(leaf)
        members = [inst]
        if isinstance(inst, Kit):
            chosen = self._rt.get_pfield(leaf, inst.selector)
            if isinstance(chosen, Bind):
                draw = self._bind_memo.get((leaf, inst.selector))
                if draw is None or draw.bind is not chosen:
                    return ()
                chosen = draw.value
            chosen = _concretize_family_selector(inst, chosen, self._rt, leaf)
            keys = chosen if isinstance(chosen, tuple) and chosen else (chosen,)
            try:
                members = [inst._resolve(key, advance=False) for key in keys]
            except (KeyError, TypeError, ValueError):
                return ()           # an unknown member is refused at lowering
        return tuple(dict.fromkeys(
            _resolve_event_synth(m, DEFAULT_COMPOSITION_SYNTH) for m in members))

    def _missing_controls(self, notes):
        """``{(pfield, SynthDef): [leaves]}`` for each control that a note's
        SynthDef does not have. *notes* maps a pfield to its leaves.

        A SynthDef missing from the manifest cannot be checked and passes,
        and so do the names the engine itself reads from a note.
        """
        from klotho.utils.playback._sc_assembly import _PFIELD_WARN_EXEMPT
        from klotho.utils.playback.supersonic.converters import _declared_controls
        controls, defs, missing = {}, {}, {}
        heads = self._slur_heads()
        for pfield, leaves in notes.items():
            if pfield in _PFIELD_WARN_EXEMPT:
                continue
            for leaf in leaves:
                head = heads.get(leaf, leaf)
                if head not in defs:
                    defs[head] = self._sounding_defs(head)
                for name in defs[head]:
                    if name not in controls:
                        controls[name] = _declared_controls(name)
                    if controls[name] is not None and pfield not in controls[name]:
                        missing.setdefault((pfield, name), []).append(leaf)
        return missing

    def _slur_heads(self):
        return {n: spec['leaf_nodes'][0]
                for spec in self._slur_specs.values()
                for n in spec['leaf_nodes']}

    @staticmethod
    def _describe_missing_controls(missing):
        def notes(leaves):
            if len(leaves) == 1:
                return f"note {leaves[0]}"
            shown = ', '.join(map(str, leaves[:6]))
            more = len(leaves) - 6
            return f"notes {shown}" + (f" and {more} more" if more > 0 else "")
        return '; '.join(f"{name!r} has no control {pfield!r} ({notes(leaves)})"
                         for (pfield, name), leaves in missing.items())

    def _check_controls_before_drawing(self, selections, pfields_list):
        """Refuse or warn before any part of a new control envelope exists.

        Refused where a selection crosses instruments and one of them lacks
        the control; a warning where it lies on a single instrument that
        does. Every selection of a ``per_node`` call is looked at first, so
        a refusal leaves none of them drawn.
        """
        lacking = {}
        heads = self._slur_heads()
        for selected in selections:
            sounding = [n for n in selected
                        if self._rt[n].get('proportion', 1) >= 0]
            self._check_envelope_overlap(pfields_list, sounding)
            missing = self._missing_controls(dict.fromkeys(pfields_list, sounding))
            if not missing:
                continue
            what = self._describe_missing_controls(missing)
            # Two bindings of one SynthDef lack it alike: no crossing.
            if len({name for n in sounding
                    for name in self._sounding_defs(heads.get(n, n))}) > 1:
                raise ValueError(
                    "apply_envelope(control=True): the passage crosses "
                    "instruments, and a control envelope can do that only "
                    f"where every instrument has the control. {what}. Draw it "
                    "over the notes that have the control, or give the others "
                    "an instrument that has it. No envelope was drawn.")
            for key, leaves in missing.items():
                lacking.setdefault(key, []).extend(leaves)
        if lacking:
            warnings.warn(
                "apply_envelope(control=True): "
                f"{self._describe_missing_controls(lacking)}. The envelope is "
                "kept, and is not heard until these notes have an instrument "
                "with that control.",
                RuntimeWarning, stacklevel=_klotho_caller_stacklevel())

    def _envelope_targets(self, env_id, desc):
        """``{pfield: [leaves]}``: the sounding notes whose value is still
        the envelope's. A note written over since plays what was written."""
        rx = self._rt._rx
        leaves = self._resolve_control_envelope_leaves(desc)
        return {p: [n for n in leaves
                    if self._wrote(env_id, rx.get_node_data(n).get(p))]
                for p in desc["pfields"]}

    def _report_missing_controls(self, touched=None):
        """Tell the composer when an edit put a note under a control envelope
        onto an instrument that lacks the control.

        The envelope is kept, so an instrument that has the control brings
        the gesture back. One edit gives one warning. Each envelope's record
        holds which of its notes lack what: a gap already told of is not told
        again, for any part of the same gesture, until it has been put right.

        ``touched`` limits the look to the notes an edit reached; ``None``
        looks at every note. Rebakes still held open would leave new notes
        out, and a verb that has more to write would be judged half done, so
        the report waits for both.
        """
        if not getattr(self, '_control_envelopes', None):
            return
        if getattr(self, '_control_report_holds', 0):
            held = self._control_report_pending
            if touched is None or held is None:
                self._control_report_pending = None
            else:
                held.update(touched)
            return
        if getattr(self, '_rebake_deferral_depth', 0):
            return                      # its flush reports
        rx = self._rt._rx
        if touched is not None:
            # Notes that left a slur sound on their own Kit member again.
            touched = {n for n in touched | self._left_a_slur
                       if n in self._rt and not self._rt.out_degree(n)}
            for spec in self._slur_specs.values():
                if not spec['leaf_set'].isdisjoint(touched):
                    touched.update(spec['leaf_nodes'])
            # in the order they sound, for the message
            touched = sorted(touched, key=self._rt.leaf_index_map.get)

        self._left_a_slur = set()

        told, found = {}, {}
        for env_id, desc in self._control_envelopes.items():
            record = self._envelope_records[env_id]

            def owned(leaves, pfield):
                return [n for n in leaves if n in self._rt and self._wrote(
                    env_id, rx.get_node_data(n).get(pfield))]

            # What was written over since has been put right.
            before = {(p, name): leaves
                      for (p, name), was in record['lacks'].items()
                      if (leaves := frozenset(owned(was, p)))}
            gesture = desc.get('split_group')
            gesture = ('one', env_id) if gesture is None else gesture
            told.setdefault(gesture, set()).update(before)
            if touched is None:
                targets, kept = self._envelope_targets(env_id, desc), {}
            else:
                targets = {p: owned(touched, p) for p in desc["pfields"]}
                if any(targets.values()):
                    # A silent note, and one the envelope let go of, keep the
                    # value it wrote and do not follow it.
                    under = self._resolved_envelope_leaf_set(env_id, desc)
                    targets = {p: [n for n in leaves if n in under]
                               for p, leaves in targets.items()}
                kept = {k: v.difference(touched) for k, v in before.items()}
            missing = self._missing_controls(targets)
            for key, leaves in missing.items():
                kept[key] = kept.get(key, frozenset()).union(leaves)
                found.setdefault(gesture, []).append((key, leaves))
            record['lacks'] = {k: frozenset(v) for k, v in kept.items() if v}
        new = {}
        for gesture, gaps in found.items():
            for key, leaves in gaps:
                if key not in told[gesture]:
                    new.setdefault(key, []).extend(leaves)
        if new:
            warnings.warn(
                "Some notes under a control envelope cannot follow it: "
                f"{self._describe_missing_controls(new)}. The envelope is "
                "kept, and is heard there again once they have an instrument "
                "with that control.",
                RuntimeWarning, stacklevel=_klotho_caller_stacklevel())

    def _report_missing_controls_under(self, nodes):
        if getattr(self, '_control_envelopes', None):
            self._report_missing_controls(
                {leaf for n in nodes for leaf in self._rt.subtree_leaves(n)})

    @contextmanager
    def _control_reports_held(self):
        """Report once, on the finished edit, for a verb made of several."""
        outermost = not getattr(self, '_control_report_holds', 0)
        if outermost:
            self._control_report_pending = set()
        self._control_report_holds = getattr(self, '_control_report_holds', 0) + 1

        def report():
            self._control_report_holds -= 1
            if outermost and self._control_report_pending != set():
                self._report_missing_controls(self._control_report_pending)
        try:
            yield
        except BaseException:
            # What was written before the error stands, so it is told of too,
            # but never in place of the error.
            with suppress(RuntimeWarning):
                report()
            raise
        report()

    def _record_control_envelope(self, selected, envelope, pfields_list, endpoint):
        self._ensure_timing_cache()
        sounding = [n for n in selected if self._rt[n].get('proportion', 1) >= 0]
        if not sounding:
            warnings.warn(
                "apply_envelope: selection resolves to no sounding leaves; envelope not applied",
                RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
            )
            return

        anchor_node, leaf_subset = self._envelope_anchor(selected)

        self._check_envelope_overlap(pfields_list, sounding)

        # An envelope splits at an instrument change, exactly as a slur does
        # (Ryan, 2026-08-31) -- but it keeps its OWN constraints. There is no
        # ">= 2 targets" rule here and no split at a rest: a slur is an arc
        # over sounding notes, an envelope is a curve over a span, so a
        # one-leaf run is still a legitimate envelope.
        runs = self._partition_by_instrument(sounding)
        # One group id per apply_envelope call that splits, so each run can
        # find the rest of its own span later -- see ``_split_group_members``.
        split_group = None
        if len(runs) > 1:
            split_group = self._next_envelope_split_group
            self._next_envelope_split_group += 1
        self._draw_over_envelopes(pfields_list, selected)
        parts = self._with_their_rests(selected, runs)
        env_ids = []
        for run, part, window in zip(
                runs, parts, self._curve_windows(runs, endpoint)):
            env_id = self._next_envelope_id
            self._next_envelope_id += 1
            self._bake_envelope(run, envelope, pfields_list, endpoint,
                                window, env_id)
            record = self._new_envelope_record(pfields_list, selected)
            record['lacks'] = {
                k: frozenset(v) for k, v in self._missing_controls(
                    dict.fromkeys(pfields_list, run)).items()}
            self._envelope_records[env_id] = record
            self._control_envelopes[env_id] = {
                "envelope": envelope,
                "pfields": list(pfields_list),
                "endpoint": endpoint,
                "anchor_node": anchor_node,
                "leaf_subset": leaf_subset if len(runs) == 1 else part,
                # what the baked values were computed against. A structural
                # edit rebakes ONLY when this no longer matches -- see
                # ``_queue_envelope_rebakes``.
                "baked_leaves": tuple(run),
                # ...and WHEN they were computed. ``scale`` moves every onset
                # without touching the leaf set, so the set alone cannot see it.
                # Normalised to the WHOLE span, not to this run: a run signed
                # against itself cannot see its own position move, and a
                # one-leaf run signed against itself is a constant (AF35-4).
                "baked_timing": self._control_envelope_timing(run, sounding, endpoint),
                # the slice of the whole curve this descriptor carries, so a
                # later rebake reproduces its VALUES rather than restarting
                # the gesture. ``(0.0, 1.0)`` for an unsplit envelope.
                "curve_window": window,
                # Absent means unsplit, exactly as an absent ``curve_window``
                # means the whole curve. Storing ``None`` instead would add a
                # key to every descriptor that has ever been serialised --
                # which is what the parity oracle caught.
                **({"split_group": split_group} if split_group is not None else {}),
            }
            env_ids.append(env_id)
        if not env_ids:
            return None
        return env_ids[0] if len(env_ids) == 1 else env_ids

    @staticmethod
    def _with_their_rests(leaves, runs):
        """*runs* of sounding notes, each with the rests that follow it (and
        the first with those before it), so that a rest woken later is still
        under the envelope, whatever part it was cut into."""
        run_of = {n: i for i, run in enumerate(runs) for n in run}
        parts, current = [[] for _ in runs], 0
        for n in leaves:
            current = run_of.get(n, current)
            parts[current].append(n)
        return [tuple(part) for part in parts]

    def _curve_windows(self, runs, endpoint):
        """The slice of the whole curve each run carries, in normalised time.

        Computed from the runs' real onsets, so a split reproduces exactly
        the values the unsplit envelope had: run *k* stretches the full curve
        so that its own window lands on its own leaves, and samples only
        inside it. That is what Ryan's ruling asks for -- a crescendo drawn
        under a phrase keeps ramping across the split, because splitting is
        about not sending control messages across an instrument boundary,
        not about restarting the gesture.
        """
        if len(runs) <= 1:
            return [(0.0, 1.0)] * len(runs)
        self._ensure_timing_cache()
        times = self._real_times
        offset = self._offset

        def bounds(leaves):
            start = min(times[n]['real_onset'] + offset for n in leaves)
            if endpoint:
                end = max(times[n]['real_onset'] + offset
                          + abs(times[n]['real_duration']) for n in leaves)
            else:
                end = max(times[n]['real_onset'] + offset for n in leaves)
            return start, end

        whole_start, whole_end = bounds([n for run in runs for n in run])
        total = whole_end - whole_start
        if total <= 0:
            return [(0.0, 1.0)] * len(runs)
        windows = []
        for run in runs:
            start, end = bounds(run)
            windows.append(((start - whole_start) / total,
                            (end - whole_start) / total))
        return windows

    def resolved_control_envelopes(self):
        """Resolve recorded control-envelope descriptors to concrete leaf spans.

        Returns
        -------
        list of dict
            One entry per active control envelope (``control=True`` at
            application time), with its envelope, target pfields, and the
            resolved leaf ids/timing — the payload the playback layer turns
            into runtime bus automation. A note is a target as long as the
            envelope was the last to write it: what the event table shows and
            what sounds are the same. An envelope over several pfields gives
            one entry per set of notes it still holds, and none when it holds
            no note.
        """
        self._ensure_timing_cache()
        result = []
        rx = self._rt._rx
        for env_id, desc in self._control_envelopes.items():
            leaves = self._resolve_control_envelope_leaves(desc)
            if not leaves:
                continue
            start, end = self._resolve_control_envelope_time_span(desc, leaves)
            # A note somebody wrote over since plays what they wrote; the
            # signal goes on along the rest of the curve. Fields that lost
            # different notes make separate entries.
            targets = {}
            for pfield in desc["pfields"]:
                still = tuple(n for n in leaves if self._wrote(
                    env_id, rx.get_node_data(n).get(pfield)))
                if still:
                    targets.setdefault(still, []).append(pfield)
            result.extend({
                "envelope": desc["envelope"],
                "pfields": pfields,
                "target_nodes": list(still),
                "time_span": (start, end),
                # The slice of the curve THIS descriptor carries. Without it
                # the runtime sampled the whole curve per descriptor, so a
                # split envelope played one hairpin per half -- ruling seven
                # violated in the only path that makes a sound, while the
                # baked pfields (what ``uc.events`` shows) looked correct.
                "curve_window": desc.get("curve_window") or (0.0, 1.0),
            } for still, pfields in targets.items())
        return result

    def remove_envelope(self, env_id) -> None:
        """
        Remove a previously applied envelope by handle, in either mode.

        Every value the envelope wrote and nobody has written over since is
        unset, so that note falls back to its inherited (parent/instrument)
        default. A value written later, by hand or by another envelope, is
        somebody else's and stays (ruling R89, last author wins).

        Only the PFIELDS are unset. An mfield that shares a name with one of
        the envelope's pfields -- a synth control named ``speaker`` or
        ``group`` beside the routing mfield of that name -- is a separate
        value and stays where the composer put it: removing the envelope
        does not move a note to another loudspeaker or track.

        Parameters
        ----------
        env_id : int or iterable of int
            The handle returned by :meth:`apply_envelope`. A LIST is accepted
            because ``apply_envelope`` returns one with ``scope="per_node"``,
            and when the selection of a control envelope crosses an
            instrument change and it splits: the documented round trip --
            keep the handle, remove it later -- has to keep working when the
            split happens, and a caller cannot be expected to know in advance
            whether their span crosses a change. Cut by an instrument given
            to its notes later, an envelope keeps its one handle, and that
            removes all of it. Removing a list removes
            every part of that one gesture; a ``None`` in it (a silent node
            got no envelope) is skipped.

        Raises
        ------
        KeyError
            If ``env_id`` is not a live envelope handle on this UC, or a list
            holds none; nothing is removed then. The handle of an envelope
            that was wholly drawn over is accepted once; it has nothing left
            to unset. In a list, a part whose notes have since been deleted
            is passed over.
        """
        many = isinstance(env_id, (list, tuple, set, frozenset))
        handles, left = [], [env_id]
        while left:                 # per_node lists hold the lists of split ones
            one = left.pop()
            if isinstance(one, (list, tuple, set, frozenset)):
                left.extend(one)
            elif one is not None or not many:
                handles.append(one)
        parts = {h: self._envelope_parts(h) for h in handles}
        spent = self._overdrawn_envelopes.intersection(handles)
        # In a list, a part that an edit has since taken away is no error; a
        # list of which nothing is left, or a number never given out, is.
        unknown = [h for h in handles if not parts[h] and h not in spent]
        if unknown and (len(unknown) == len(handles) or any(
                h not in range(self._next_envelope_id) for h in unknown)):
            raise KeyError(f"No envelope with id {unknown[0]}")
        self._overdrawn_envelopes -= spent
        gone = {part for found in parts.values() for part in found}
        for part in gone:
            self._control_envelopes.pop(part, None)
            self._baked_envelopes.pop(part, None)
            del self._envelope_records[part]
        for node in self._rt.nodes if gone else ():
            names = [k for k, v in self._rt._rx[node].items()
                     if type(v) is EnvelopeValue and v.env_id in gone]
            if names:
                self._invalidate_bind_memo_subtree([node], names)
                # The pfield's own slot only: removing a name from both
                # namespaces took every same-named mfield with it (docket
                # AUD-140), so a note routed to loudspeaker 17 fell back to
                # the inherited 12.
                self._rt._param_layer._pop_storage_keys(self._rt, node, names)

    def _envelope_parts(self, handle):
        """The live envelopes a handle names: more than one where a later
        change of instrument cut it, and still those left if the first went."""
        found = [e for e in self._envelope_records if self._drawn_as(e) == handle]
        return found or [e for e in (handle,) if e in self._envelope_records]

    def apply_envelope(self,
                       envelope: Envelope,
                       pfields: Union[str, list, tuple],
                       node: Union[int, list, tuple, set],
                       *,
                       offset: int = 0,
                       take: Union[int, None] = None,
                       scope: Literal["span", "per_node"] = "span",
                       control: bool = False,
                       endpoint: bool = True) -> Union[int, list[int]]:
        """
        Apply an envelope to a contiguous leaf span within this UC.

        Haddad's, in kind (docket DOC-5): thesis sect8.2.2 treats the
        Temporal Unit as a « reservoir de donnees quelconques » -- "a
        reservoir of arbitrary data" -- and applying a curve across a span
        of its leaves is that idea made concrete. The *hierarchical* half
        of the machinery this writes into is Klotho's own; see the class
        docstring for why the two claims are kept apart.

        Parameters
        ----------
        envelope : Envelope
            Envelope specification to apply.
        pfields : str, or list or tuple of str
            Target parameter field(s). Overlap is allowed across different
            fields. Two overlapping spans on the SAME field are rejected only
            when ``control=True``; with ``control=False`` the later
            application simply takes over the notes it covers. That asymmetry
            is deliberate: a baked envelope is one value per note, so the
            last one written is well defined. Two CONTROL envelopes on one
            field and span are two live signals driving one parameter, which
            is not.
        node : int | list | tuple | set
            Node selector. A single node resolves to subtree leaves. An iterable
            can be treated either as one combined span (``scope="span"``) or as
            independent per-node applications (``scope="per_node"``).
        offset : int, default=0
            Leaf offset into the resolved contiguous selection.
        take : int, optional
            Number of leaves to include from ``offset``. If omitted, uses all
            leaves from ``offset`` to the end of the resolved selection.
        scope : {"span", "per_node"}, default="span"
            How the node selection is interpreted.  ``"span"`` treats all
            resolved leaves as one contiguous group.  ``"per_node"`` gives
            each node in the iterable its own independent envelope.
        control : bool, default=False
            ``False`` samples the curve once per note, at its onset.
            ``True`` writes the same values (for inspection) and also moves
            the parameter continuously during playback, through a
            ``__klEnvCtrl`` control synth. See Notes for what each does
            after an edit.
        endpoint : bool, default=True
            If True, envelope span is onset-to-end of the selected sounding
            leaves.  If False, span is onset-to-onset.
            
        Returns
        -------
        int | list[int] | None
            A handle for :meth:`remove_envelope`. A list with
            ``scope="per_node"``, and with ``control=True`` when the
            selection crosses an instrument change. ``None`` when nothing in
            the selection sounds.

        Notes
        -----
        **The envelope follows the music** (ruling R88). After an edit that
        moves the notes under it -- new children, a graft, a removal, a
        changed proportion -- the curve is read again at the new onsets, and
        a note that is new inside the passage gets a value.

        **The last author wins** (ruling R89). That second reading is not a
        new gesture, so it leaves alone every value written since the
        envelope was applied: by hand on a note, by a write above the notes,
        or by another envelope. Applying an envelope again is a new gesture
        and does overwrite them.

        **Silence.** A note silenced under a baked envelope (the default)
        stays under it, and the curve under the others does not move (ruling
        R91). A control envelope lets go of a silenced note, is cut in two at
        a change of instrument, and is dropped with a warning when an edit
        destroys the group it was drawn on or silences all of its notes.

        **Every instrument under a control envelope needs the control**
        (ruling R87). Drawn across instruments of which one lacks it, the
        envelope is refused; drawn on a single instrument that lacks it, it
        is kept with a ``RuntimeWarning``. When a later edit brings in an
        instrument without the control, the edit stands, a ``RuntimeWarning``
        says which notes do not follow, and the envelope waits there for an
        instrument that does. A note without an instrument counts as the
        default synth, a Kit note as the member it selects. A SynthDef that
        Klotho does not know, and a member still to be drawn at random,
        cannot be checked and pass; what is missing is then printed when the
        unit is played.

        Raises
        ------
        ValueError
            If the selection is invalid or non-contiguous, ``offset``/``take``
            overflows the bounds, ``scope`` is invalid, no pfield is named,
            or -- **only when ``control=True``** -- a same-pfield overlap is
            detected, or the passage crosses instruments and one of them
            lacks the control. Nothing is drawn.
        TypeError
            If *envelope* is not an :class:`~klotho.dynatos.Envelope`, or
            *pfields* holds anything but names.
        """
        if not isinstance(envelope, Envelope):
            raise TypeError(
                f"envelope must be an Envelope; got {type(envelope).__name__}: "
                f"{envelope!r}. A line from 0 to 1 is Envelope([0, 1])."
            )
        pfields_list = (list(pfields) if isinstance(pfields, (list, tuple))
                        else [pfields])
        if not pfields_list:
            raise ValueError("apply_envelope needs at least one pfield name")
        for name in pfields_list:
            if not isinstance(name, str):
                raise TypeError(
                    f"pfields must be a name or a list of names; got "
                    f"{type(name).__name__}: {name!r}"
                )
        apply_fn = (self._record_control_envelope if control
                    else self._record_baked_envelope)
        if scope == "span":
            selected = self._resolve_leaf_selection(node=node)
            selected = self._apply_offset_take(selected, offset=offset, take=take)
            if control:
                self._check_controls_before_drawing([selected], pfields_list)
            return apply_fn(selected, envelope, pfields_list, endpoint)
        elif scope == "per_node":
            selections = [self._apply_offset_take(group, offset=offset, take=take)
                          for group in self._resolve_per_node_leaf_groups(node)]
            if control:
                self._check_controls_before_drawing(selections, pfields_list)
            return [apply_fn(selected, envelope, pfields_list, endpoint)
                    for selected in selections]
        else:
            raise ValueError(f"Unknown scope: {scope}")

    def _partition_non_rest_segments(self, leaves, rest_set):
        segments = []
        current = []
        for leaf in leaves:
            if leaf in rest_set:
                if len(current) >= 2:
                    segments.append(tuple(current))
                current = []
            else:
                current.append(leaf)
        if len(current) >= 2:
            segments.append(tuple(current))
        return segments

    def _same_overlay_instrument(self, a, b):
        """Whether two leaves count as the same instrument for an OVERLAY.

        Ryan, 2026-08-31: *"Slurs only make sense across the same
        instrument. Same with control envs."* This is the predicate that
        sentence needs, and it reuses the ties charter's own rather than
        inventing a second definition of "same instrument":
        ``_tie_instruments_join`` is §5's ``instrument_key`` component,
        already implemented for tie joining, with all of its normalisation
        (UNBOUND is its own kind and never silently the default synth;
        strings by canonical def name; instances by identity, else equality
        AND equal ``defName``, because bare ``==`` is defName-blind).

        Plus ``group``, and only plus ``group``. The rest of §5's composite
        key is deliberately out, measured rather than assumed:

        * ``kit_voice_key`` differs between consecutive leaves of a rotating
          family BY CONSTRUCTION -- §5 says so -- so reusing it would
          shatter every slur over a kit passage into single-note runs, and a
          run under two members dissolves. Measured, the lowering already
          sounds that same passage as ONE synth with no warning.
        * ``voice_count`` would split a slur running from a single note into
          a double stop, which is ordinary notation. A tie needs matching
          arity because it MERGES two notes into one sound; a slur merges
          nothing, and the lowering already expands every event in an arc to
          the group maximum so the voice count never changes mid-slur.

        ``group`` stays in for the reason §5 puts it there: the scheduler
        re-points the out bus by group, and a slur additionally pools voices
        at lowering, so a cross-track slur carries the hazard a cross-track
        tie carries.

        ``speaker`` joins it for exactly that reason one level finer. It
        picks the LANE within the track's bus -- which physical loudspeaker
        the voice comes out of -- and a slur lowers to one synth held from
        its head, so a slur spanning a speaker change would play entirely
        out of the head's loudspeaker and say nothing about the change. In
        a 24-speaker installation that is a sound arriving fifty feet from
        where it was written. Splitting there renders the move the composer
        wrote; a source travelling DURING one held note is a separate
        feature, not this one.

        Comparison is always on the RESOLVED walk, never on binding
        presence -- adjacent leaves routinely agree purely by inheritance.
        """
        # deferred, matching this package's idiom for reaching into
        # utils.playback: _sc_assembly imports thetos.instruments at module
        # scope, so a top-level import here would close the cycle.
        from klotho.utils.playback._sc_assembly import _tie_instruments_join
        if not _tie_instruments_join(self.get_instrument(a),
                                     self.get_instrument(b)):
            return False
        if self.get_mfield(a, 'speaker') != self.get_mfield(b, 'speaker'):
            return False
        return self.get_mfield(a, 'group') == self.get_mfield(b, 'group')

    def _partition_by_instrument(self, leaves):
        """Split a run of leaves wherever the instrument or the track changes.

        Each leaf is compared against its RUN'S HEAD rather than its
        neighbour, matching the shape ``_tie_join_reason`` uses for a tie
        group: the head is what the run is, so it is what a candidate has to
        match.
        """
        runs = []
        current = []
        for leaf in leaves:
            if current and not self._same_overlay_instrument(current[0], leaf):
                runs.append(current)
                current = [leaf]
            else:
                current.append(leaf)
        if current:
            runs.append(current)
        return runs

    def _split_segments_at_instrument_changes(self, segments):
        """Apply the instrument split to already-rest-partitioned runs.

        A slur needs at least two adjacent sounding leaves, so a run left
        alone on one instrument is not a slur and is dropped here -- exactly
        as ``_partition_non_rest_segments`` drops a run of one beside a rest.
        """
        out = []
        for segment in segments:
            for run in self._partition_by_instrument(list(segment)):
                if len(run) >= 2:
                    out.append(tuple(run))
        return out

    def _slur_runs(self, selected):
        """The arcs a selection makes: its runs of two or more adjacent
        sounding notes on one instrument and track.

        A caller who asked for a slur is told what they did not get, and why.
        An instrument change that leaves
        no run is refused, because nothing in the selection shows it. Rests
        that leave no run are visible in the score and give a warning and no
        slur. Notes left over beside an arc are named in a warning.
        """
        rests = {n for n in selected if self._rt[n].get('proportion', 1) < 0}
        for n in selected:
            if n not in rests and isinstance(self.get_instrument(n), Effect):
                raise ValueError(
                    f"A slur cannot cover node {n}: it is bound to an effect, "
                    f"which changes a running insert and plays no note. Slur "
                    f"the notes on either side of it."
                )
        between_rests = self._partition_non_rest_segments(selected, rests)
        runs = self._split_segments_at_instrument_changes(between_rests)
        if between_rests and not runs:
            raise ValueError(
                "Slur selection crosses an instrument change and leaves no "
                "run of two or more adjacent notes on one instrument. A slur "
                "only means something within one instrument on one track.")
        covered = {n for run in runs for n in run}
        left_out = [n for n in selected if n not in rests and n not in covered]
        if not runs:
            warnings.warn(
                "apply_slur: no slur applied; "
                + ("no two adjacent notes in the selection sound" if rests
                   else f"node {selected[0]} is a single note"), RuntimeWarning,
                stacklevel=_klotho_caller_stacklevel())
        elif left_out:
            warnings.warn(
                f"apply_slur: node(s) {', '.join(map(str, left_out))} stay outside "
                f"the slur: a rest or an instrument change leaves each of them "
                f"alone", RuntimeWarning,
                stacklevel=_klotho_caller_stacklevel())
        return runs

    def _validate_slur_segment(self, segment, reserved_sets=None):
        proposed_set = set(segment)
        for spec in self._slur_specs.values():
            if proposed_set.intersection(spec['leaf_set']):
                raise ValueError("Slurs cannot overlap")
        if reserved_sets:
            for reserved_set in reserved_sets:
                if proposed_set.intersection(reserved_set):
                    raise ValueError("Slurs cannot overlap within requested per-node applications")
        return proposed_set

    def _validate_slur_selection(self, selected, reserved_sets=None):
        if len(selected) < 2:
            raise ValueError("Slur requires at least two leaves")
        rest_set = {n for n in selected if self._rt[n].get('proportion', 1) < 0}
        segments = self._partition_non_rest_segments(selected, rest_set)
        if not segments:
            raise ValueError("Slur selection has no segment with at least two sounding leaves")
        proposed_set = set(selected)
        proposed_range = self._selection_index_range(selected)
        for spec in self._slur_specs.values():
            if proposed_set.intersection(spec['leaf_set']):
                raise ValueError("Slurs cannot overlap")
        if reserved_sets:
            for reserved_set in reserved_sets:
                if proposed_set.intersection(reserved_set):
                    raise ValueError("Slurs cannot overlap within requested per-node applications")
        self._refuse_envelopes_in_turns(selected)
        return proposed_set, proposed_range

    def _refuse_envelopes_in_turns(self, selected):
        """A slur is one held synth, and a control of it follows one signal
        at a time: a second envelope may take over, but not in the middle."""
        reach = {}
        for env_id, desc in self._control_envelopes.items():
            for pfield in desc["pfields"]:
                at = [i for i, n in enumerate(selected) if self._wrote(
                    env_id, self._rt._rx.get_node_data(n).get(pfield))]
                if not at:
                    continue
                for first, last in reach.setdefault(pfield, []):
                    if at[0] <= last and first <= at[-1]:
                        raise ValueError(
                            f"two control envelopes on {pfield!r} take turns "
                            "under this slur, and a slur is one held note that "
                            "can follow only one of them. Remove one of the "
                            "envelopes, or slur the notes of each apart.")
                reach[pfield].append((at[0], at[-1]))

    def _register_slur(self, selected):
        proposed_set, proposed_range = self._validate_slur_selection(selected)
        slur_id = self._next_slur_id
        self._next_slur_id += 1
        self._slur_specs[slur_id] = {
            'leaf_nodes': selected,
            'leaf_set': proposed_set,
            'index_range': proposed_range
        }
        # Its notes now sound on the synth of the first one.
        self._report_missing_controls(set(selected))
        return slur_id

    def apply_slur(self,
                   node: Union[int, list, tuple, set],
                   offset: int = 0,
                   take: Union[int, None] = None,
                   mode: Literal["span", "per_node"] = "span") -> Union[int, list[int]]:
        """
        Apply a slur to a contiguous leaf span within this UC.

        Parameters
        ----------
        node : int | list | tuple | set
            Node selector. A single node resolves to subtree leaves. An iterable
            can be treated either as one combined span (`mode=\"span\"`) or as
            independent per-node applications (`mode=\"per_node\"`).
        offset : int, default=0
            Leaf offset into the resolved contiguous selection.
        take : int, optional
            Number of leaves to include from `offset`. If omitted, uses all leaves
            from `offset` to the end of the resolved selection.
        mode : {"span", "per_node"}, default="span"
            Selection interpretation mode.

        Returns
        -------
        int | list[int]
            Slur identifier, or list of identifiers when `mode=\"per_node\"`
            applies. In per-node mode, the return value is always a list.

        Raises
        ------
        ValueError
            If the selection is non-contiguous, overflows the offset/take
            bounds, resolves to fewer than two leaves, overlaps an existing
            slur, crosses an instrument change that leaves no two adjacent
            notes on one instrument, or covers a note bound to an effect; or
            if mode is invalid.

        Warns
        -----
        RuntimeWarning
            If rests leave no two adjacent sounding notes (no slur is
            applied), or if a rest or an instrument change leaves some note
            of the selection on its own, outside the slur.

        Notes
        -----
        **A slur survives later edits by ABSORBING them.** If a slurred leaf
        grows children -- through ``subdivide``, ``graft_subtree``,
        ``insert_child``, ``move_subtree``, or the same verbs reached through
        ``uc._rt`` -- those children take its place in the arc. A rest among
        them splits the arc into the runs either side of it, and a run left
        with fewer than two adjacent sounding leaves dissolves with a
        ``RuntimeWarning``. A note inserted among music the arc does NOT
        already cover is an intruder and splits it: a slur is authored by
        explicit selection, never by an edit landing nearby. So is a note
        that a ``move_subtree`` leaves BETWEEN slurred notes without moving
        it: carry two slurred notes past an unslurred one and the arc splits
        either side of it rather than taking it in.

        There is no bound on how far an arc can grow this way. A three-note
        slur under a forty-leaf graft becomes a forty-two-note slur, without
        a warning -- a slur is a phrase marking, not a size contract.

        **The intruder rule has one exception, a tie: the slur grows.** When
        an edit ties a slurred note to the note just before it, the two are
        one sound, and the slur grows to take that earlier note in. It does
        so whichever way the tie comes about: ``insert_child`` puts a note
        in front of a slurred note marked ``tied``, ``move_subtree`` carries
        one directly behind a note the arc does not cover,
        ``make_sounding`` wakes the rest in front of one, the note is marked
        ``tied`` where it stands, or what stood between the two is taken
        away. Worked example: a rest, then 3 (tied), 4 and 5 slurred, with 3
        and 4 under node 2; ``move_subtree(2, 7)`` leaves ``1 5 6~3 4``, and
        the arc covers 5, 6~3 and 4.

        The slur does not grow where a slur could not have been drawn. If
        the earlier note plays another instrument, or already lies under
        another slur, the tied note goes over to it and this slur keeps its
        remaining notes. If the edit carries the tied note away from them,
        the runs on either side are slurs of their own. In each case a run
        left with fewer than two notes is no slur.

        **Growing a leaf in one step and in several steps may give different
        arcs**, and this is deliberate rather than a rounding error. Each
        edit heals against the music that exists at that moment, which is the
        honest reading of an incremental API. Measured on a four-note slur
        whose second note grows three children, the middle one a rest::

            uc.subdivide(n, (1, -1, 1))          -> two arcs, the second
                                                    covering the third child
            three separate insert_child calls    -> two arcs, the second NOT
                                                    covering the third child

        The third child differs because in the stepwise form the rest has
        already split the arc by the time it arrives, so it is no longer
        landing inside music the arc covers. Nothing batches edits to hide
        this.

        See Also
        --------
        make_rest : splits any slur it silences, by the same rule.
        """
        if mode == "span":
            selected = self._resolve_leaf_selection(node=node)
            selected = self._apply_offset_take(selected, offset=offset, take=take)
            selected = self._snap_to_tie_heads(selected)
            if len(selected) < 2:
                raise ValueError("Slur requires at least two leaves")
            segments = self._slur_runs(selected)
            slur_ids = []
            reserved_sets = []
            for segment in segments:
                self._validate_slur_segment(segment, reserved_sets)
                slur_id = self._register_slur(segment)
                reserved_sets.append(set(segment))
                slur_ids.append(slur_id)
            return slur_ids[0] if len(slur_ids) == 1 else slur_ids
        if mode == "per_node":
            groups = self._resolve_per_node_leaf_groups(node)
            # PLANNED WHOLE, INSTALLED AT THE END, for the reason
            # ``_reshape_slur`` states and this branch used to ignore: a
            # refusal partway through must not leave arcs registered under
            # ids the caller never received. Measured before this: a
            # per-node call over two groups, the second crossing an
            # instrument change, raised -- and left ``{0: (2, 3)}`` behind
            # with ``_next_slur_id`` advanced. The composer's call failed, so
            # they reasonably believe nothing happened, while those notes are
            # silently pooled into a legato they cannot name to remove.
            #
            # ``_validate_slur_segment`` already checks each candidate
            # against both the live specs and the segments reserved earlier
            # in this same call, so planning changes nothing about which
            # selections are legal -- only about what survives a refusal.
            planned = []
            reserved_sets = []
            for group in groups:
                selected = self._apply_offset_take(group, offset=offset, take=take)
                selected = self._snap_to_tie_heads(selected)
                for segment in self._slur_runs(selected):
                    self._validate_slur_segment(segment, reserved_sets)
                    reserved_sets.append(set(segment))
                    planned.append(segment)
            return [self._register_slur(segment) for segment in planned]
        raise ValueError(f"Unknown mode: {mode}")

    def _snap_to_tie_heads(self, selected):
        """Snap a slur selection onto tie-group heads (charter sect8).

        Tie groups are atomic for slur membership: a continuation is part
        of the head's sound, so a selection touching one has exactly one
        lossless meaning — the group, addressed by its head. Order is
        preserved; duplicates collapse.
        """
        head_of = {}
        for g in self._rt.tie_groups:
            if len(g) > 1:
                for n in g:
                    head_of[n] = g[0]
        if not head_of:
            return selected
        out, seen = [], set()
        for n in selected:
            h = head_of.get(n, n)
            if h not in seen:
                seen.add(h)
                out.append(h)
        return type(selected)(out) if isinstance(selected, tuple) else out

    def _reshape_slur(self, slur_id, segments):
        """Install the segments one arc became, under ONE identity rule.

        The first surviving segment keeps the id ``apply_slur`` returned;
        only genuine fragments mint. That is the rule ``_remap_slur_specs``
        applies, and these two pre-heals used to contradict it -- they
        deleted the spec and re-registered every segment, so an arc that
        merely lost a member came back under a NEW id through
        ``uc.prune``/``uc.remove_subtree`` while the identical edit through
        ``uc._rt.prune`` preserved it. ``_slur_id`` is not internal:
        ``apply_slur`` returns it, it is a column of ``uc.events``, and the
        lowering keys voice pooling and slur teardown on it, so a caller
        holding the documented handle simply lost the arc.

        Computed whole, installed at the end, for the same reason the seam
        is: a refusal partway through must not leave a half-rewritten spec
        under an id the caller never saw (SLUR-A1).
        """
        rebuilt = {}
        next_id = self._next_slur_id
        for i, segment in enumerate(segments):
            if i == 0:
                new_id = slur_id
            else:
                new_id = next_id
                next_id += 1
            rebuilt[new_id] = {
                'leaf_nodes': tuple(segment),
                'leaf_set': set(segment),
                'index_range': tuple(self._selection_index_range(segment)),
            }
        if self._control_envelopes:
            self._left_a_slur = (self._left_a_slur
                                 | self._slur_specs[slur_id]['leaf_set'])
        del self._slur_specs[slur_id]
        self._slur_specs.update(rebuilt)
        self._next_slur_id = next_id
        if not segments:
            warnings.warn(
                "Slur removed: fewer than two adjacent sounding leaves remain",
                RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
            )

    def _resplit_overlays_at_instrument_changes(self):
        """Re-apply the instrument split to every live overlay.

        The THIRD enforcement site, and the one that is not optional. Ryan's
        ruling says an overlay splits at an instrument change; authoring and
        the structural heal between them do not deliver that, because
        ``set_instrument`` changes the instrument without touching the
        structure. Measured before this existed: binding a mid-arc leaf to a
        different synth bumped ``_instruments_version``, ran no heal, and
        left the arc spanning two instruments -- so an arc drawn before the
        binding quietly kept a shape the ruling forbids, and the mid-slur
        warning at lowering stayed reachable.

        The accepted cost, stated plainly because a caller meets it:
        ``set_instrument`` can now rewrite a slur the caller is holding, and
        mint an id they never saw. That is the trade Ryan took over leaving
        the hole open.

        An envelope's halves are NOT rebaked. Their values are already on
        the leaves and each half inherits its own slice of the parent's
        curve window, so the split changes bookkeeping and nothing audible
        -- which is the ruling for envelopes.
        """
        # ``set_instrument`` runs during ``__init__``, before either overlay
        # store exists, and it is hot enough that the common case -- a unit
        # with no overlays at all -- should cost one attribute lookup.
        slur_specs = getattr(self, '_slur_specs', None)
        control_envelopes = getattr(self, '_control_envelopes', None)
        if not slur_specs and not control_envelopes:
            return
        for slur_id, spec in list((slur_specs or {}).items()):
            members = list(spec['leaf_nodes'])
            runs = self._partition_by_instrument(members)
            if len(runs) <= 1:
                continue
            self._reshape_slur(slur_id, [tuple(run) for run in runs
                                         if len(run) >= 2])

        for env_id, desc in list((control_envelopes or {}).items()):
            self._split_envelope_at_instrument_changes(env_id, desc)

    def _split_envelope_at_instrument_changes(self, env_id, desc):
        """Split one control envelope wherever its leaves change instrument.

        Shared by ``set_instrument`` and the structural heal, so the two
        cannot drift into answering the same musical question differently --
        the failure this whole area exists to remove.

        The halves are NOT rebaked. Their values are already on the leaves,
        and each half inherits its own slice of the parent's curve window, so
        the split changes bookkeeping and nothing audible. That is Ryan's
        ruling for envelopes: splitting keeps control messages inside one
        instrument, it does not restart the gesture.
        """
        resolved = self._resolve_control_envelope_leaves(desc)
        runs = self._partition_by_instrument(resolved)
        if len(runs) <= 1:
            return
        start, end = desc.get("curve_window") or (0.0, 1.0)
        width = end - start
        # A split of an already-split run joins the SAME group: the group is
        # the whole original gesture, however many times it has been cut, so
        # its span stays the span every window is a fraction of.
        split_group = desc.get("split_group")
        if split_group is None:
            split_group = self._next_envelope_split_group
            self._next_envelope_split_group += 1
        del self._control_envelopes[env_id]
        record = self._envelope_records.pop(env_id)
        new_ids = []
        parts = self._with_their_rests(self._governed_leaves(desc), runs)
        for run, part, (inner_start, inner_end) in zip(
                runs, parts, self._curve_windows(runs, desc["endpoint"])):
            new_id = env_id if run is runs[0] else self._next_envelope_id
            if run is not runs[0]:
                self._next_envelope_id += 1
            self._control_envelopes[new_id] = {
                **desc,
                "leaf_subset": part,
                "baked_leaves": tuple(run),
                # filled in below, once every sibling is registered
                "baked_timing": None,
                "curve_window": (start + inner_start * width,
                                 start + inner_end * width),
                "split_group": split_group,
            }
            new_ids.append(new_id)
            self._envelope_records[new_id] = {
                **record, 'yields': set(record['yields']),
                'lacks': {k: v.intersection(run)
                          for k, v in record['lacks'].items()
                          if not v.isdisjoint(run)},
                'cover': record['cover'] | self._with_ancestors(run),
                'handle': record.get('handle', env_id)}
            self._sign_envelope_values(run, {env_id: new_id})
        # The signature has to be recorded against the SAME span its reader will
        # normalise against, and the reader (``_timing_moved`` via
        # ``_split_group_span``) uses the whole GROUP. Recording it against the
        # leaves of the descriptor being cut is only the same span while that
        # descriptor is the whole envelope: the moment a group member is itself
        # re-split, the two bases differ and every new descriptor reads STALE on
        # creation with nothing moved -- so the next edit anywhere rebaked them
        # over the composer's own later ``set_pfields``, which is the ENV-6
        # last-write-wins promise the gate exists to keep. Hence: after the loop,
        # when the group is complete.
        for nid in new_ids:
            nd = self._control_envelopes[nid]
            nd["baked_timing"] = self._control_envelope_timing(
                self._resolve_control_envelope_leaves(nd),
                self._split_group_span(nd), nd["endpoint"])

    def _sign_envelope_values(self, nodes, new_ids, others_live=True):
        """Re-sign the envelope values on *nodes*: ``{old id: new id}``.

        A value by any other envelope is left alone, or, where the others are
        not ``others_live`` (in a copy that did not receive them), becomes a
        plain number.
        """
        for node in nodes:
            raw = self._rt._rx[node]
            for pfield, value in raw.items():
                if type(value) is not EnvelopeValue:
                    continue
                if value.env_id in new_ids:
                    raw[pfield] = EnvelopeValue(value, new_ids[value.env_id])
                elif not others_live:
                    raw[pfield] = float(value)
        self._rt._param_layer._effective_cache = None

    def _split_slurs_for_rests(self, nodes_to_rest: set[int]):
        for slur_id, spec in list(self._slur_specs.items()):
            if not spec['leaf_set'].intersection(nodes_to_rest):
                continue
            segments = self._partition_non_rest_segments(
                list(spec['leaf_nodes']), nodes_to_rest)
            self._reshape_slur(slur_id, segments)

    def _invalidate_slurs_for_removed_nodes(self, removed_set):
        for slur_id, spec in list(self._slur_specs.items()):
            if not spec['leaf_set'].intersection(removed_set):
                continue
            remaining = [n for n in spec['leaf_nodes'] if n not in removed_set]
            rest_set = {n for n in remaining
                        if self._rt[n].get('proportion', 1) < 0}
            segments = self._partition_non_rest_segments(remaining, rest_set)
            self._reshape_slur(slur_id, segments)

    # ``_heal_slurs_after_subdivide`` and ``_heal_envelopes_after_subdivide``
    # lived here. They were the ABSORB implementation, reachable from exactly
    # two verbs; the seam now absorbs on every path, so they became dead the
    # moment ``_owner_absorbs_leaf_growth`` went. Their logic is not lost --
    # it is in ``_remap_slur_specs`` and ``_remap_control_envelopes``, with
    # the five amendments the originals lacked (tie-head snapping, a
    # foreign-slur split point, dedupe, time ordering, and an atomic rewrite).

    def _drop_control_envelope(self, env_id):
        del self._control_envelopes[env_id]
        del self._envelope_records[env_id]

    def _filter_envelopes_for_rests(self, affected_leaves):
        """Release silenced notes from the CONTROL envelopes over them.

        A baked envelope keeps a silenced note, and nothing under it moves.
        """
        for env_id, desc in list(self._control_envelopes.items()):
            touched = False
            if desc["leaf_subset"] is not None:
                if self._leaf_subset_intersects(desc["leaf_subset"], affected_leaves):
                    desc["leaf_subset"] = self._leaf_subset_subtract(
                        desc["leaf_subset"], affected_leaves
                    )
                    touched = True
            else:
                anchor_leaves = set(self._rt.subtree_leaves(desc["anchor_node"]))
                if anchor_leaves.intersection(affected_leaves):
                    touched = True
            if not touched:
                continue
            if not self._resolve_control_envelope_leaves(desc):
                warnings.warn(
                    "Control envelope removed: all target leaves are now rests",
                    RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
                )
                self._drop_control_envelope(env_id)
            else:
                self._rebake_envelope(env_id, desc)

    def _invalidate_envelopes_for_removed_nodes(self, removed_set):
        """Release notes about to go from the CONTROL envelopes over them.

        A baked envelope hears of it from the tree, like any other edit.
        """
        for env_id, desc in list(self._control_envelopes.items()):
            if desc["anchor_node"] in removed_set:
                warnings.warn(
                    "Control envelope removed: anchor node was destroyed",
                    RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
                )
                self._drop_control_envelope(env_id)
                continue
            if (desc["leaf_subset"] is not None
                    and self._leaf_subset_intersects(desc["leaf_subset"], removed_set)):
                desc["leaf_subset"] = self._leaf_subset_subtract(
                    desc["leaf_subset"], removed_set
                )
                if not self._resolve_control_envelope_leaves(desc):
                    warnings.warn(
                        "Control envelope removed: all target leaves were destroyed",
                        RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
                    )
                    self._drop_control_envelope(env_id)
                else:
                    self._rebake_envelope(env_id, desc)

    def _relocate_id_keyed_state(self, mapping):
        """Follow the content when the fused tree reassigns node ids.

        Registered as the tree's id-state observer, so a verb reached
        THROUGH ``uc._rt`` -- the preserved family's ``insert``/``extract``/
        ``scale``, or a positional ``insert_child`` -- heals the same
        overlays this unit's own deleters heal. (Until AUD-9 that sentence
        named ``scale`` while ``CompositionalTree`` had no ``scale`` override
        at all, so the announcement it describes never fired and a reader who
        stopped at this paragraph concluded ``scale`` was covered. The override
        now exists, which is what makes the sentence true rather than merely
        qualified by the paragraph below.) ``mapping`` is total over
        surviving ids: an id absent from it was destroyed.

        Overlays are MOVED here, and a control envelope is additionally
        REBAKED -- but only when the leaf-surface announcement is what
        reached this function, and only when the edit actually changed the
        leaves that envelope resolves to. ``_queue_envelope_rebakes`` holds
        both gates and explains them.

        (This docstring used to say overlays are never rebaked, "because
        re-resolving them here would read a timing cache the mutation has
        not finished invalidating". Both halves were wrong. The cache keying
        is correct -- ``_ensure_timing_cache`` tests
        ``_timing_cache_version != _rt._structure_version`` -- and the real
        hazard is that this same observer is ALSO reached mid-mutation, from
        ``Tree.insert_child`` before ``_post_mutation`` runs and from
        ``RhythmTree._respell`` before it writes node data.
        At those two moments the new nodes have no metric layer at all and a
        rebake dies inside ``_compute_timing_cache``. That is what the
        announcement gate is for.)
        """
        leaves, heads = self._surface_before
        self._surface_before = (
            {mapping[n] for n in leaves if n in mapping},
            {mapping[n]: mapping[h] for n, h in heads.items()
             if n in mapping and h in mapping})
        self._remap_bind_memo(mapping)
        self._remap_slur_specs(mapping)
        self._remap_control_envelopes(mapping)
        # The slur half splits at an instrument change inside its own
        # segmentation, where identity and ordering are settled together.
        # The envelope half has no such segmentation -- it is a curve over a
        # span, not an arc over notes -- so it splits here, through the SAME
        # method ``set_instrument`` uses. One implementation, because two
        # would be two answers to one musical question.
        #
        # Gated on the announcement for the reason the paragraph above spells
        # out, and which the split half was written straight past: this
        # observer is ALSO reached mid-mutation, from ``Tree.insert_child``
        # and from ``RhythmTree._respell``, and at those two moments the new
        # nodes have no metric layer, so ``_curve_windows`` ->
        # ``_ensure_timing_cache`` dies with ``KeyError: 'metric_duration'``
        # (AF35-3). Every verb that can create an instrument boundary --
        # ``scale``, ``insert``, ``extract``, ``insert_child``,
        # ``graft_subtree``, ``subdivide``, and now ``set_instrument`` --
        # announces again once ``super()`` has returned, so nothing that
        # needs healing is lost by waiting for the safe moment.
        if getattr(self._rt, '_announcing_leaf_surface', False):
            for env_id, desc in list(self._control_envelopes.items()):
                self._split_envelope_at_instrument_changes(env_id, desc)
            self._surface_before = self._read_surface()
        # a correspondence published to a mirror target is keyed by the ids
        # that just moved, so it no longer describes this unit
        self._mirror_id_map = None
        self._mirror_bind_targets = None
        if getattr(self._rt, '_announcing_leaf_surface', False):
            self._report_missing_controls()

    #: Members of slurs cut since the last report on missing controls.
    _left_a_slur = frozenset()

    #: For a unit saved before this was kept: every note counts as new.
    _surface_before = (frozenset(), {})

    def _read_surface(self):
        """The sounding leaves, and the head of every tie continuation.

        A rest does not count: a note silenced under an overlay and sounded
        again is new to it, and joins as a new note there would.
        """
        rx = self._rt._rx
        return ({n for n in self._rt.leaf_nodes
                 if rx.get_node_data(n).get('proportion', 1) >= 0},
                {tail: group[0] for group in self._rt.tie_groups
                 for tail in group[1:]})

    def _remap_bind_memo(self, mapping):
        if not self._bind_memo:
            return
        self._bind_memo = {
            (mapping[node], key): value
            for (node, key), value in self._bind_memo.items()
            if node in mapping
        }

    def _remap_slur_specs(self, mapping):
        """Follow every slur through a structural edit, ABSORBING growth.

        Ryan's ruling, 2026-08-30: *"if I subdivide a leaf inside a slur
        group, the subdivisions also participate in the slur. If those
        subdivs include a rest, we split the slur. Slurs must connect at
        least two adjacent leaves."* So a member that survived the edit but
        stopped being a leaf hands its place to the leaves it grew, rather
        than being dropped -- which is what this function used to do, and
        what made the raw tree and the owning unit answer one musical
        question two different ways.

        The whole rewrite is computed into a fresh dict and installed at the
        end. That is not tidiness: the old code deleted a spec before
        re-registering its segments, so a mid-heal refusal left the slur
        simply gone, or half-rewritten under an id the caller never saw
        (SLUR-A1). Nothing here can raise, and nothing is visible until all
        of it is.
        """
        if not self._slur_specs:
            return
        leaf_order = list(self._rt.leaf_nodes)
        leaf_index = {leaf: i for i, leaf in enumerate(leaf_order)}
        current_leaves = set(leaf_order)

        # PASS 1 -- resolve members. Absence from the mapping is death;
        # a survivor that is no longer a leaf is absorbed into what it grew.
        resolved = {}
        held = {}
        for slur_id, spec in self._slur_specs.items():
            members = []
            for leaf in spec['leaf_nodes']:
                target = mapping.get(leaf)
                if target is None:
                    continue
                if target in current_leaves:
                    members.append(target)
                    held[target] = slur_id
                else:
                    members.extend(self._rt.subtree_leaves(target))
            resolved[slur_id] = members

        # PASS 2 -- shape each member list into spans ``apply_slur`` could
        # have authored, then install. ``held`` is complete before any of
        # this runs, which is what lets a foreign claim act as a split point.
        rebuilt = {}
        dissolved = 0
        next_id = self._next_slur_id
        for slur_id, members in resolved.items():
            # a leaf another slur still holds DIRECTLY is a split point, not
            # a member and not an error (SLUR-A1). Absorbing an ancestor's
            # span must never swallow a slur drawn inside it: the deeper,
            # more specific arc keeps its notes.
            def mine(node):
                """False for a leaf another slur still holds directly.

                One definition, used at both points where a node can enter
                this arc: the member expansion below, and again after tie
                snapping, which can fold a member onto a head a different
                slur owns. Two hand-written copies of this test would let a
                later reader delete one and measure no change.
                """
                return held.get(node, slur_id) == slur_id

            kept, seen = [], set()
            for node in members:
                if not mine(node) or node in seen:
                    continue
                seen.add(node)
                kept.append(node)
            # TIME order, not splice order: the effective-PT build marks
            # ``leaf_nodes[0]`` and ``leaf_nodes[-1]``, so a spec stored out
            # of order puts the arc's markers on the wrong notes (SLUR-A3).
            #
            # ``eligible``: a note may arrive as growth only if the edit placed
            # it (``move_subtree`` says what it carried; any other edit is
            # compared with the surface before it) or placed its head or its head was already under THIS arc --
            # a member, or the tie tail of one. (Judged at the head: a tie
            # group is one note.) A move REORDERS notes that already existed,
            # so it can leave a note the composer never slurred between two
            # they did, under a parent whose other leaves are all members --
            # which passes the provenance test below although nothing grew.
            # Measured before this: slur (1, 3, 4, 5) with 3, 4 under node 2,
            # then ``move_subtree(2, 7)``, stored (1, 5, 6, 3, 4) -- note 6
            # inside the legato (SLUR-A2). The contiguity re-check further
            # down did its job; it only ever saw a run the admission had
            # already closed up.
            #
            # "Under this arc" is the half a set of placed leaves cannot say,
            # and leaving it out cost the composer notes they DID slur: move
            # a slurred note out of a parent it was the only child of, and
            # that parent sounds where it was, with the note's tail -- under
            # the arc all along -- now tied to it. Refusing that tail cut the
            # legato off an unmoved slurred note, or deleted the slur
            # (review of SLUR-A2, measured on 1, 3~5, 6, 7 with 3 moved into
            # 6: (3, 7) instead of (1, 2, 3, 7)).
            #
            # ``_growth_eligible`` is the ONE definition of this; the
            # control-envelope half asks the same question of the same edit.
            kept = self._absorb_leaves_grown_inside(
                [n for n in kept if n in leaf_index], leaf_index,
                eligible=self._growth_eligible(
                    mapping[n] for n in self._slur_specs[slur_id]['leaf_nodes']
                    if n in mapping))
            # Tie groups are atomic for slur membership (07_TIES_CHARTER
            # sect 8): a continuation is part of the head's sound and can
            # never be a member. ``apply_slur`` snaps; this heal never did,
            # so a graft could register a continuation and even land
            # ``_slur_end`` on it (SLUR-A4).
            #
            # This runs AFTER the grown-inside pass, not before. Subdividing
            # a tie continuation MAKES a new continuation -- the first child
            # inherits the tie -- so snapping first leaves a fresh
            # continuation to be absorbed as an ordinary member by the very
            # next step. Measured while writing this: the arc came back as
            # (2, 7, 8, 4) with 7 a continuation of member 2.
            #
            # ``eligible`` above does not reach this step. A member that
            # sounded as its own attack (tied after a rest) and that the edit
            # leaves right after a note the arc does not cover is now that
            # note's continuation, and the snap folds it onto that note,
            # which joins the arc: the slur grows. ``apply_slur`` states this as
            # the rule for a tie (review of SLUR-A2, finding NF1).
            kept = [n for n in self._snap_to_tie_heads(kept)
                    if n in leaf_index and mine(n)]
            kept.sort(key=leaf_index.__getitem__)

            rest_set = {n for n in kept
                        if self._rt[n].get('proportion', 1) < 0}
            segments = []
            # ...and split at an instrument change, the third site Ruling B
            # names. Growth inherits its parent's instrument, so absorb
            # cannot itself mix two -- but ``move_subtree`` and
            # ``graft_subtree`` carry bindings in with them. Measured before
            # this line: moving a ``kl_tri`` leaf into a ``kl_saw`` arc left
            # the arc stored across both.
            for run in self._partition_non_rest_segments(kept, rest_set):
                for piece in self._contiguous_slur_segments(list(run)):
                    segments.extend(
                        self._split_segments_at_instrument_changes([piece]))

            for i, segment in enumerate(segments):
                if i == 0:
                    new_id = slur_id      # an unsplit slur keeps its identity
                else:
                    new_id = next_id
                    next_id += 1
                rebuilt[new_id] = {
                    'leaf_nodes': tuple(segment),
                    'leaf_set': set(segment),
                    'index_range': tuple(self._selection_index_range(segment)),
                }
            if not segments:
                dissolved += 1

        self._slur_specs = rebuilt
        self._next_slur_id = next_id
        if dissolved:
            # the envelope half has warned on the identical death since it
            # was written; the slur half died silently (SLUR-B1)
            warnings.warn(
                f"Slur removed: fewer than two adjacent sounding leaves "
                f"remain ({dissolved} slur{'s' if dissolved > 1 else ''})",
                RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
            )

    def _growth_eligible(self, authored):
        """The notes an edit may hand an overlay as growth.

        The notes it placed: those ``move_subtree`` says it carried, or, for
        every other edit, the ones that were not sounding before it. The
        notes the overlay held before it (``authored``, its pre-edit members,
        by the ids they have now), and the tie tails of those as the surface
        stood before the edit: "already under this overlay" is the half a
        set of placed leaves cannot say.

        Shared by BOTH overlays, because ruling R87 bounds both by the same
        thing: self-repair may take in what grew inside the range and follow
        what moved, never a note the composer saw and left out. Before the
        envelope half asked this, a move that carried two of an envelope's
        notes past one it did not cover took that note in and overwrote its
        value -- measured: envelope on (1, 3, 4, 5) with 3 and 4 under node
        2, ``move_subtree(2, 7)``, stored (1, 5, 6, 3, 4) and note 6's amp
        went 0.1 -> 0.5, while the slur over the same notes split around it
        (F32).
        """
        placed = getattr(self._rt, '_leaf_surface_placed', None)
        heads_before = getattr(self._rt, '_leaf_surface_heads_before',
                               None) or {}
        if placed is None:
            leaves_before, heads_before = self._surface_before
            placed = set(self._rt.leaf_nodes) - leaves_before
        authored = tuple(authored or ())
        eligible = set(placed).union(authored)
        authored_set = set(authored)
        eligible.update(continuation
                        for continuation, head in heads_before.items()
                        if head in authored_set)
        return eligible

    def _absorb_leaves_grown_inside(self, members, leaf_index, eligible=None):
        """Take in a leaf that appeared INSIDE music this overlay covers.

        Used by BOTH overlays. The arc language below is written for slurs
        because that is where the rule was derived, but a control envelope
        needs exactly the same thing and for the same reason: without it the
        two heal one edit differently and the envelope is left with a hole
        in its ramp.

        Ryan made R12 the tie-breaker for the remaining edge cases on
        2026-08-31: where two readings are defensible, take the one a
        composer would guess. Two cases need it, and one rule answers both.

        A tie CONTINUATION is not a note, it is the tail of the head's
        sound, so it is never a member (charter sect 8) and growth under it
        is invisible to a rule keyed on membership. Subdivide a tied-over
        half note inside a slur and every player reads the first half as
        still tied and the second as a new note UNDER THE SAME SLUR -- a
        slur breaks at a rest or where the composer lifts it, not because
        someone shortened a note underneath it. Without this the arc
        dissolved (SLUR-B4).

        The second case is sequential growth: after the first of three
        inserts under a slurred note, the ex-leaf is no longer a member, so
        inserts two and three would land as intruders and split the arc that
        one ``subdivide`` keeps whole (SLUR-A5). Ryan ruled that sequential
        and one-shot growth MAY diverge and must not be hidden by batching
        edits -- this is not batching. Each edit still heals against what
        exists at that moment; the rule simply reads what the new leaf IS.

        The test is provenance, not proximity: every OTHER leaf under the
        newcomer's parent must already belong to this overlay, as a member
        or as a tie continuation of one, and the newcomer must fall strictly
        INSIDE the span. So a note inserted beside music the overlay does
        not already cover is still an intruder and still splits, which is
        the property ``_remap_slur_specs`` has always defended -- a slur is
        authored by explicit selection, never by an edit landing nearby.

        Provenance is still only a proxy for newness, and ``eligible`` is
        where the edit can supply the real thing: when it is given, a note
        whose HEAD is outside it is never a newcomer, whatever its siblings
        are. A ``move_subtree`` that carries a member away can leave a note
        the composer never selected strictly inside the span, under a parent
        whose every other leaf is a member -- provenance passes, and nothing
        grew (SLUR-A2).

        The test is made at the head because a tie group is one note (R15:
        groups atomic). A move re-ties: the tail a carried note leaves
        behind belongs to whatever now precedes it. Judged leaf by leaf, one
        note gets two answers -- a re-tied tail whose new head the move
        placed was refused, cutting a slurred, unmoved note off the arc; and
        a carried tail tied onto a note the composer left OUT was admitted,
        and the tie snap in ``_remap_slur_specs`` took that note in whole.

        **Rests are skipped in the sibling scan, and that is load-bearing.**
        A rest can NEVER be a member: ``apply_slur`` partitions them out and
        this remapper strips them again at the end. So requiring a rest
        sibling to be covered is a test nothing can pass, and it disabled
        absorption permanently under any parent holding one. Measured, the
        cost was not merely a missed absorption: the newcomer then read as
        an intruder, the arc split into two one-note runs, and BOTH were
        discarded -- a rest sitting OUTSIDE the arc entirely destroyed a
        slur the composer had authored. Rests are handled correctly further
        down, where one among the members splits the arc.

        **There is no exemption for the root, and that is also deliberate.**
        An earlier version skipped ``parent is root`` on the reasoning that
        top-level beats are the piece itself. Measured, that made the answer
        depend on an invisible structural detail rather than on the music:
        ``prolatio=(1,1,1,1)`` and ``prolatio=((4,(1,1,1,1)),)`` are the same
        four beats with identical onsets and durations, and the same edit
        absorbed under the wrapper and split the arc in two under the flat
        tree. One musical question, two answers, decided by where the
        brackets happened to fall -- which is the exact failure this whole
        chunk exists to remove.
        """
        if len(members) < 2:
            return members
        head_of = {}
        for group in self._rt.tie_groups:
            for continuation in group[1:]:
                head_of[continuation] = group[0]
        # min/max, not first/last: the caller has not normalised order yet,
        # and this must not become a second place that guarantees it. Time
        # ordering is settled at ONE point, after tie snapping.
        current = list(members)
        # EVERY leaf is a candidate, and the positional window that used to
        # stand here is gone. It restricted the scan to ``low < i < high``
        # over the members' own positions -- so growth at the FIRST member
        # arrived before ``low`` and growth at the LAST arrived after
        # ``high``, and neither could ever be seen. Measured on a two-note
        # slur whose last member grew three children: ``uc.subdivide`` gave
        # the whole growth, three ``add_child`` calls gave one leaf of three,
        # and the arc's ``_slur_end`` moved from t=2.667 to t=2.0 -- the
        # legato releasing two thirds of a beat early with two sounding
        # leaves left outside the arc.
        #
        # It was never the rule. Provenance is, and the geometry contradicted
        # a principle this file's own tests already state by name: the tail
        # EXTENDS, it does not retreat. A window that silently narrows a
        # correctness rule to buy speed is the wrong trade, so the speed is
        # bought below instead, where it costs no meaning.
        # ONE pass, judged against the arc as it stood when the edit arrived.
        #
        # This used to iterate to a fixpoint, re-judging each round against
        # the leaves it had just absorbed, and that is what let an OUTSIDER
        # in. Measured on a four-beat unit with the arc on beats 2-3 and
        # beat 3 grown: round one correctly refuses beat 1, because a leaf
        # of the growth is not covered yet; round two absorbs that leaf, and
        # now every other leaf under the root IS covered, so beat 1 -- a
        # note the composer looked at and did not select -- joins the arc.
        # The arc ate the music it was drawn to exclude.
        #
        # A single pass is also the honest reading of the rule. Growth UNDER
        # a member is not this function's job at all: pass 1 above already
        # expands a member that stopped being a leaf into everything it
        # grew, however many leaves that is. What is left for this pass is
        # the sequential case -- one new leaf arriving beside music the arc
        # already covers, one announcement at a time -- so a second round
        # can only ever be answering a question no edit asked.
        covered = set(current)
        positions = [leaf_index[n] for n in current]
        low, high = min(positions), max(positions)
        # STRICTLY INSIDE THE SPAN, and the attempt to widen this is worth
        # recording because it produced a worse defect than the one it fixed.
        #
        # The window is genuinely wrong at the EDGES: growth under the first
        # member lands before ``low`` and under the last after ``high``, so
        # stepwise edge growth keeps only the first child of what the member
        # grew and the legato releases early. That is a real defect and it is
        # filed (ABSORB-1), with its pins marked xfail rather than deleted.
        #
        # It was fixed here by also admitting a candidate whose parent was
        # "a node the arc reaches into without lying wholly within"
        # (``0 < held < len(covered)``). MEASURED, that predicate does not
        # mean what it says: it is true of the parent of ANY edge member of
        # ANY arc in a nested tree. Combined with the sibling test -- vacuous
        # whenever that parent has exactly one uncovered sounding leaf -- an
        # arc whose edge sits inside an eighth-note pair swallowed the other
        # eighth, triggered by a structural edit ANYWHERE in the unit,
        # including at the far end of the bar. A fuzz over disjoint edits gave
        # 645 over-admissions in 2296 cases where the shipped code gave none,
        # and the envelope half made it audible: a note the composer never
        # named driven to amp 0.0, i.e. silent.
        #
        # The two defects are NOT symmetrical. Refusing growth loses an
        # extension a composer can re-apply; admitting an outsider silently
        # rewrites music they did select, and no oracle here catches it --
        # ``slur_contract_violations`` returns clean for a widened arc,
        # because a widened arc is still contiguous, ordered and authorable.
        #
        # And the discriminator is genuinely NEWNESS, not shape: in the
        # append case the admitted leaf is new, in the failing case it is a
        # leaf the composer looked at and did not select, and the two are
        # structurally identical. Newness is not derivable from the mapping
        # -- the announcement passes an identity mapping over the post-edit
        # nodes -- so it comes in through ``eligible``. ``move_subtree``,
        # which reorders leaves that already existed and can leave a note the
        # composer did not select BETWEEN members (SLUR-A2), says what it
        # carried; every other edit is compared with the surface before it.
        # ABSORB-1 is still open: that surface is what closing it needs.
        newcomers = []
        # ``subtree_leaves`` memoized per parent: the scan is over every
        # leaf, but a parent's leaves are walked once, which is what the
        # positional window was really paying for.
        sounding_under = {}
        for leaf, i in leaf_index.items():
            if leaf in covered:
                continue
            # a note whose head the edit neither placed nor found under
            # this overlay was already sounding, outside it, before the
            # edit: the composer saw it and did not select it, so it is
            # never growth. Judged at the head -- a tie group is one note
            if (eligible is not None
                    and head_of.get(leaf, leaf) not in eligible):
                continue
            parent = self._rt.parent(leaf)
            if parent is None:
                continue
            if not low < i < high:
                continue
            siblings = sounding_under.get(parent)
            if siblings is None:
                siblings = [n for n in self._rt.subtree_leaves(parent)
                            if self._rt[n].get('proportion', 1) >= 0]
                sounding_under[parent] = siblings
            others = [n for n in siblings if n != leaf]
            if not others:
                continue
            if all(n in covered or head_of.get(n) in covered
                   for n in others):
                newcomers.append(leaf)
        return current + newcomers

    def _contiguous_slur_segments(self, moved):
        """Partition relocated slur members into spans ``apply_slur`` could
        have authored.

        A stored slur is consecutive in leaf order except for tie
        continuations, which ``_snap_to_tie_heads`` folded onto their heads
        -- those stay legal gaps as long as the head owning them is the
        member just before. Any other leaf inside the span is an intruder,
        and the run splits there. Fragments below two notes are not slurs
        and are dropped.
        """
        if len(moved) < 2:
            return []
        leaf_order = list(self._rt.leaf_nodes)
        leaf_index = {leaf: i for i, leaf in enumerate(leaf_order)}
        head_of = {}
        for g in self._rt.tie_groups:
            for n in g[1:]:
                head_of[n] = g[0]
        ordered = sorted(moved, key=leaf_index.__getitem__)
        segments, current = [], [ordered[0]]
        for prev, nxt in zip(ordered, ordered[1:]):
            gap_ok = all(
                head_of.get(leaf_order[i]) == prev
                for i in range(leaf_index[prev] + 1, leaf_index[nxt])
            )
            if gap_ok:
                current.append(nxt)
            else:
                segments.append(current)
                current = [nxt]
        segments.append(current)
        return [seg for seg in segments if len(seg) >= 2]

    def _remap_envelope_record(self, record, mapping):
        """Move an envelope's private half to the nodes' new ids."""
        record['yields'] = {(mapping[n], p) for n, p in record['yields']
                            if n in mapping}
        record['cover'] = {mapping[n] for n in record['cover']
                           if n in mapping}
        def grown(nodes):
            return frozenset(
                leaf for n in nodes if n in mapping
                for leaf in (self._rt.subtree_leaves(mapping[n])
                             if self._rt.out_degree(mapping[n]) else (mapping[n],)))
        record['edges'] = grown(record['edges'])
        record['lacks'] = {k: grown(v) for k, v in record['lacks'].items()}

    def _remap_control_envelopes(self, mapping):
        """Follow every envelope, of either mode, through a structural edit.

        Ryan, 2026-08-31, asked whether control envelopes should absorb the
        way slurs now do: *"Yes. The overall theme here is 'common sense'
        and 'reasonable expectations'."* So a target that stopped being a
        leaf hands its place to the leaves it grew, exactly as a slur member
        does.

        Absorption is the ONLY rule shared with slurs. An envelope is a
        curve over a SPAN, not an arc over sounding notes: it does not split
        at a rest, and one surviving target does not dissolve it. Those are
        properties of a slur, derived from what a slur IS, and copying them
        across by symmetry would be a different feature wearing this one's
        clothes.
        """
        if getattr(self._rt, '_announcing_leaf_surface', False):
            self._push_envelope_values_down()
        if not self._envelope_records:
            return
        leaf_index = {leaf: i for i, leaf in enumerate(self._rt.leaf_nodes)}
        touched = []
        for store, env_id, desc in self._envelopes():
            baked_mode = store is self._baked_envelopes
            anchor = mapping.get(desc["anchor_node"])
            record = self._envelope_records[env_id]
            if anchor is None and baked_mode:
                # Pruning a group promotes its notes; the envelope written
                # into them goes on governing the ones that are left.
                anchor = self._rt.root
                if desc["leaf_subset"] is None:
                    desc["leaf_subset"] = desc["baked_leaves"] or ()
            self._remap_envelope_record(record, mapping)
            if anchor is None:
                warnings.warn(
                    "Control envelope removed: anchor node was destroyed",
                    RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
                )
                del store[env_id]
                del self._envelope_records[env_id]
                if store is self._baked_envelopes:
                    # Gone without a warning, so its handle stays good once.
                    self._overdrawn_envelopes.add(env_id)
                continue
            desc["anchor_node"] = anchor
            # ``baked_leaves`` records which leaves the STORED VALUES were
            # computed for, and the gate in ``_queue_envelope_rebakes``
            # compares it against the leaves the envelope resolves to now.
            # It has to move with the ids or the gate is comparing two
            # different address spaces and can only ever answer "changed" --
            # measured: an ``insert_child`` at the top of the bar re-asserted
            # an envelope over a span it never touched, reverting the user's
            # own later ``set_pfields`` and flattening a stored ``Bind`` to
            # the float it happened to evaluate to. That is both halves of
            # the regression ``784a3b5`` fixed, alive through the relocation
            # door that commit never covered, and it breaks ENV-6's promise
            # that a later write wins.
            #
            # Ids ONLY, never expanded through growth: a baked leaf that grew
            # children SHOULD read as changed, because the values genuinely no
            # longer cover what the envelope now spans. The remap removes the
            # FALSE positives and keeps every true one.
            #
            # A DEATH is a true positive and needs saying explicitly. Simply
            # dropping the dead id was the first version here, and measured,
            # it made the gate MATCH: ``extract`` killed a leaf, the survivors
            # remapped one-to-one, and baked equalled resolved -- so an
            # envelope whose span had just lost a note read as untouched and
            # kept every value it had computed for the longer span. The
            # values were computed for a set that no longer exists, so the
            # descriptor reads as stale, and ``None`` is the one thing no
            # resolved tuple can equal.
            baked = desc.get("baked_leaves") or ()
            desc["baked_leaves"] = (
                None if any(n not in mapping for n in baked)
                else tuple(mapping[n] for n in baked)
            )
            # The signature is NOT discarded here, and that is the whole point.
            # A relocation is exactly the moment onsets move, so the recorded
            # numbers are the only surviving record of what the stored values
            # were computed against -- dropping them to "unknown" is what let
            # ``scale`` through, since it renumbers ids while keeping the leaf
            # set one-to-one, so identity matches and only timing can tell.
            # Positional comparison stays valid because ``baked_leaves`` is
            # remapped IN ORDER just above. It is dropped only when the leaf set
            # itself died, where identity already forces the rebake.
            if desc["baked_leaves"] is None:
                desc["baked_timing"] = None
            if desc["leaf_subset"] is None:
                # anchor-based: targets are re-derived from the subtree on
                # every resolve, so membership needs no repair -- but the
                # BAKED values do, and only the UC verbs used to rebake them
                touched.append(desc)
                continue
            moved, seen = [], set()
            for n in desc["leaf_subset"]:
                target = mapping.get(n)
                if target is None:
                    continue
                grown = ((target,) if target in leaf_index
                         else tuple(self._rt.subtree_leaves(target)))
                for g in grown:
                    if g in leaf_index and g not in seen:
                        seen.add(g)
                        moved.append(g)
            if not moved:
                if not baked_mode:
                    warnings.warn(
                        "Control envelope removed: all target leaves were destroyed",
                        RuntimeWarning,
                    stacklevel=_klotho_caller_stacklevel()
                    )
                del store[env_id]
                del self._envelope_records[env_id]
                if store is self._baked_envelopes:
                    # Gone without a warning, so its handle stays good once.
                    self._overdrawn_envelopes.add(env_id)
                continue
            # time order, so the stored subset reads as the span it is
            moved.sort(key=leaf_index.__getitem__)
            # ...and the SAME grown-inside rule the slur half uses. Without
            # it the two overlays heal one edit differently: measured, after
            # two sequential inserts under a shared target the slur read
            # (1, 2, 6, 7, 4) and the subset read (1, 2, 6, 4), leaving leaf
            # 7 -- a sounding leaf strictly inside the envelope's span --
            # with NO value for the pfield the envelope controls. A hole in
            # the ramp, and a stored subset with a positional gap that
            # ``apply_envelope`` refuses to author ("Selection must be
            # contiguous in left-to-right tree order").
            #
            # Ryan ruled that sequential and one-shot growth may diverge. He
            # did not rule that two overlays may heal the same edit
            # differently, and neither reading licenses a hole where music
            # GREW inside the span. (A hole where a note the composer left
            # out sits is a different case, below.)
            #
            # ``move_subtree`` is the edit that can leave a note the composer
            # left OUT between notes they selected, and this half used to
            # admit it while the slur half refused it (SLUR-A2 review, NF3).
            # Ruling R87 settles the admit: self-repair never takes in tree
            # the overlay was never drawn over (F32). Measured before: envelope
            # on (1, 3, 4, 5), ``move_subtree(2, 7)``, subset (1, 5, 6, 3, 4)
            # and note 6's amp overwritten 0.1 -> 0.5.
            #
            # So the envelope keeps its own notes and leaves 6 uncovered: the
            # subset is (1, 5, 3, 4), a gap ``apply_envelope`` would not author
            # but which this half ALREADY stores for every other leaf it does
            # not cover inside its span -- a note ``insert_child`` or
            # ``uc._rt.insert`` lands between members, and a member
            # ``make_rest`` silences, each leave one. The values are the ones
            # a split into (1, 5) and (3, 4) would bake, since a split's curve
            # windows come from the same onsets; the gap keeps the one handle
            # ``apply_envelope`` returned naming the whole gesture.
            moved = self._absorb_leaves_grown_inside(
                moved, leaf_index,
                eligible=self._growth_eligible(
                    mapping[n] for n in desc["leaf_subset"] if n in mapping))
            # the helper appends newcomers, so time order is settled HERE,
            # after it -- exactly as the slur half settles it after snapping
            moved.sort(key=leaf_index.__getitem__)
            desc["leaf_subset"] = tuple(moved)
            touched.append(desc)
        if touched:
            self._queue_envelope_rebakes(touched)

    def _queue_envelope_rebakes(self, descriptors):
        """Rebake now, or after the caller's last node-data write.

        A rebake WRITES pfields. ``UC.subdivide`` copies the ex-leaf's
        pfields onto every new child AFTER the structural edit -- i.e. after
        this seam has already run -- so a rebake here would be overwritten
        by that copy and the envelope would silently flatten. The unit's own
        verbs therefore hold the rebake open until they have finished
        writing; a raw ``uc._rt.*`` edit has no such tail and rebakes at
        once.

        Rebaking is gated on the leaf-surface announcement. The same
        observer is reached mid-mutation from :meth:`Tree.insert_child`,
        which announces BEFORE ``_post_mutation`` has written
        ``metric_duration`` for the new node -- a rebake there dies inside
        ``_compute_timing_cache``. (``_relocate_id_keyed_state`` used to
        blame a stale timing cache for this; measured, the cache keying is
        correct -- it tests ``_timing_cache_version != _structure_version``
        -- and the real hazard is the missing metric layer at that other
        seam.)
        """
        if not getattr(self._rt, '_announcing_leaf_surface', False):
            return
        # ONLY the envelopes this edit actually changed. Queueing every
        # surviving descriptor was measured to re-assert every envelope in
        # the unit on ANY structural edit anywhere -- which silently
        # overwrote a later ``control=False`` envelope on the same pfield
        # (Ryan's ENV-6 ruling promises those resolve last-write-wins) and
        # replaced a ``Bind`` stored inside the span with a scalar, so the
        # callable never ran again. Before this seam rebaked at all, an edit
        # outside an envelope's span could not touch its values; that
        # property is restored here rather than traded away.
        # A pure TIMING change is invisible to the leaf-set comparison below --
        # ``scale`` reweights events without adding or removing one -- so the
        # onsets the bake sampled are compared too (AUD-9). A descriptor with no
        # recorded timing (a copy of a control envelope) reads as moved: being
        # read once too often costs time and changes no note, because a rebake
        # writes only what the envelope owns.
        rx = self._rt._rx
        ids = {id(d): env_id for _, env_id, d in self._envelopes()}

        def _stale(d):
            env_id = ids[id(d)]
            governed, span = self._envelope_reach(env_id, d)
            if tuple(governed) != tuple(d.get("baked_leaves") or ()):
                return True
            now = self._control_envelope_timing(
                span, self._split_group_span(d), d["endpoint"])
            if now is not None and now != d.get("baked_timing"):
                return True
            # A note nobody has written since it was silent, now sounding, or
            # one that left a group with a later author.
            return any(
                not self._wrote(env_id, rx.get_node_data(n).get(p))
                and self._envelope_takes(env_id, n, p)
                for n in governed for p in d["pfields"]
                if rx.get_node_data(n).get('proportion', 1) >= 0)

        with self._split_group_pass():
            descriptors = [d for d in descriptors if _stale(d)]
        if not descriptors:
            return
        pending = getattr(self, '_pending_envelope_rebakes', None)
        if pending is None:
            pending = []
            self._pending_envelope_rebakes = pending
        for desc in descriptors:
            if not any(desc is held for held in pending):
                pending.append(desc)
        if not getattr(self, '_rebake_deferral_depth', 0):
            self._flush_envelope_rebakes()

    def _flush_envelope_rebakes(self):
        """Rebake every queued envelope once, after all splicing is done.

        Once, and at the end: a rebake bumps ``_structure_version``, which
        invalidates the timing cache it just read. Timings are provably
        unchanged across that bump, so interleaving rebakes with splices is
        a cost rather than a correctness bug -- one full timing recompute
        per envelope instead of one for all of them.
        """
        pending = getattr(self, '_pending_envelope_rebakes', None)
        if not pending:
            return
        self._pending_envelope_rebakes = []
        queued = {id(desc) for desc in pending}
        # Latest first: a note new under two envelopes belongs to the one
        # drawn last, and the earlier one then finds it taken. A part cut off
        # an envelope is as old as the envelope.
        live = sorted(((env_id, desc) for _, env_id, desc in self._envelopes()
                       if id(desc) in queued),
                      key=lambda e: self._drawn_as(e[0]), reverse=True)
        with self._split_group_pass():
            for env_id, desc in live:
                self._rebake_envelope(env_id, desc)

    @contextmanager
    def _deferred_envelope_rebakes(self):
        """Hold rebakes open across a verb that still has node writes to make."""
        self._rebake_deferral_depth = getattr(self, '_rebake_deferral_depth', 0) + 1
        try:
            yield
        finally:
            self._rebake_deferral_depth -= 1
            if not self._rebake_deferral_depth:
                self._flush_envelope_rebakes()
        self._report_missing_controls()

    def make_rest(self, node) -> None:
        """
        Make one or more nodes (and their subtrees) rests, splitting
        intersecting slurs and filtering control envelopes.

        When multiple nodes are passed, the affected-leaf set is collected
        across all of them before slur splitting and envelope filtering, so
        slurs/envelopes that touch the combined set are healed exactly once.

        Parameters
        ----------
        node : int or iterable of int
            The node ID (or iterable of node IDs) to convert to rests.
        """
        nodes = self._coerce_node_targets(node)
        affected: set = set()
        for n in nodes:
            affected.add(n)
            affected.update(self._rt.descendants(n))
        affected_leaves = {n for n in affected if n in self._rt.leaf_nodes}
        # The slur pre-heal that used to run HERE is gone. Since the verb was
        # wired to the seam (TIE-3/TIE-4), the seam heals this edit anyway --
        # from inside the write, against the tree as it actually ends up --
        # so the pre-heal was a second mechanism answering the same question
        # a moment too early.
        #
        # And it answered WRONG. ``make_rest`` clears ``tied`` on every leaf
        # it silences (a tied rest is illegal, charter sect1), so a leaf that
        # was a continuation of a rested note is an ordinary NOTE once the
        # write lands -- but the pre-heal, running first, still saw a
        # continuation and dropped it out of the arc. Measured over 2430
        # cases across four tree shapes: 46 disagreements between
        # ``uc.make_rest`` and ``uc._rt.make_rest``, and in every one the
        # seam-only answer kept music the pre-heal discarded. Removing it
        # takes the count to zero and changes no other test in the suite.
        #
        # R12 lens 2 is what it broke: one musical question, two answers
        # depending on the handle -- and here the PUBLIC handle was the wrong
        # one.
        super().make_rest(nodes)
        self._filter_envelopes_for_rests(affected_leaves)

    def make_sounding(self, node) -> None:
        """
        Bring one or more nodes (and their subtrees) back out of rest.

        Parameters
        ----------
        node : int or iterable of int
            The node ID (or iterable of node IDs) to bring back.

        Notes
        -----
        This override adds nothing to
        :meth:`~klotho.chronos.temporal_units.TemporalUnit.make_sounding`,
        and that absence is the point worth recording here.
        :meth:`make_rest` does two CompositionalUnit-specific things on the
        way down: it SPLITS any slur that crosses the newly rested leaves
        into surviving segments, and it DROPS control envelopes whose
        target leaves all became rests. Neither writes down what it
        destroyed, so neither can be undone. A split slur stays split and a
        dropped envelope stays dropped; re-apply them if you want them
        back.

        What comes back is the rhythm: the leaves sound again, and the
        ancestor chain is un-rested with them so the change survives the
        next recompute. Ties are not restored either -- see
        :meth:`~klotho.chronos.rhythm_trees.RhythmTree.make_sounding`.
        """
        super().make_sounding(node)

    def subdivide(self, node, S) -> None:
        """
        Subdivide one or more leaf nodes, handing each note's values to the
        notes it becomes and healing slurs and envelopes.

        Parameters
        ----------
        node : int, node handle, selector, or iterable of these
            The leaf or leaves to subdivide, each by the same *S*.
        S : tuple
            Valid subdivisions tuple (integers or nested (D, S) tuples).

        Raises
        ------
        ValueError
            If a node is not found or is not a leaf. Nothing is changed.
        """
        nodes = self._coerce_node_targets(node)
        # items() returns EFFECTIVE values, so this copy materializes whatever
        # the node inherited as a raw override on each new child. Harmless for
        # a plain value -- a later write above clears it again (AUD-47) -- but
        # fatal for a Bind: a raw Bind on a leaf makes that leaf its own read
        # set, so Bind.index collapses to 0 of 1. Binds inherit; do not copy.
        # An envelope's value is not copied either: the envelope hands it down.
        held = {}
        for n in nodes:
            if n not in self._rt:
                continue                # refused by name just below
            data = self._rt.items(n)
            awaited = self._awaiting_envelopes(n)
            held[n] = tuple(
                {k: v for k, v in data.items()
                 if k in names and not isinstance(v, (Bind, EnvelopeValue))}
                for names in (self._rt.pfield_names - awaited,
                              self._rt.mfield_names))

        # The tree's own leaf-surface seam absorbs the new leaves into every
        # span the ex-leaf anchored, so this verb no longer heals anything
        # itself -- it only has to hold the envelope REBAKE open until the
        # pfield copy below is done, or the copy would overwrite the values
        # the rebake just wrote.
        # The copied mfields repeat what the notes already had, so they are no
        # change of voice and announce none.
        with (self._deferred_envelope_rebakes(),
              self._rt._instrument_announcements_held()):
            self._rt.subdivide(nodes if len(nodes) > 1 else nodes[0], S)
            self._invalidate_timing_cache()
            for n, (pfields, mfields) in held.items():
                for child in list(self._rt.successors(n)):
                    if pfields:
                        self._rt.set_pfields(child, **pfields)
                    if mfields:
                        self._rt.set_mfields(child, **mfields)

    def graft_subtree(self, node: int, subtree, mode: str = 'replace'):
        """Graft *subtree* at a leaf, healing slurs and control envelopes.

        Same contract as :meth:`TemporalUnit.graft_subtree`; this override
        exists so the graft heals the spans that reference the replaced leaf,
        exactly as :meth:`subdivide` does. Without it the two ways of adding
        structure agree about parameters but not about slurs.
        """
        node = self._coerce_singleton_node_target(node, 'graft_subtree')
        with self._deferred_envelope_rebakes():
            result = self._rt.graft_subtree(node, subtree, mode)
            self._invalidate_timing_cache()
        return result

    def add_child(self, parent, **attr):
        """Add a child node (``label`` is coerced to ``proportion``); see :meth:`Tree.add_child`."""
        parent = self._coerce_singleton_node_target(parent, 'add_child')
        if 'label' in attr and 'proportion' not in attr:
            attr = dict(attr)
            attr['proportion'] = attr.pop('label')
        new_rt_node = self._rt.add_child(parent, **attr)
        self._invalidate_timing_cache()
        return new_rt_node

    def prune(self, node):
        """Remove a node and promote its children, healing slurs/envelopes that referenced it.

        The children take the node's place. When that takes a renumbering, a
        node id or handle kept from before can name another note (see
        :meth:`~klotho.topos.graphs.trees.Tree.prune`); fields, instruments,
        slurs and envelopes go with their notes.

        Raises ``ValueError``, changing nothing, if the unit would be left
        with a bare root (see
        :meth:`~klotho.chronos.rhythm_trees.RhythmTree.prune`).
        """
        node = self._coerce_singleton_node_target(node, 'prune')
        # The refusal has to come BEFORE the invalidations below, which
        # write: refused after them, the call still dropped the slurs and
        # envelopes on ``node`` and wiped its memoized Bind draws, so the
        # next read re-rolled the composer's music (RT-26, ruling ON-6
        # part 2).
        self._rt._refuse_stripping_the_root('prune', node)
        removed_set = {node}
        self._invalidate_slurs_for_removed_nodes(removed_set)
        self._invalidate_envelopes_for_removed_nodes(removed_set)
        self._invalidate_bind_memo(removed_set)
        self._rt.prune(node)
        self._invalidate_timing_cache()

    def remove_subtree(self, node):
        """Remove a node and its descendants, healing slurs/envelopes that referenced them.

        Raises ``ValueError``, changing nothing, if ``node`` is the root's
        only child (see
        :meth:`~klotho.chronos.rhythm_trees.RhythmTree.remove_subtree`).
        """
        node = self._coerce_singleton_node_target(node, 'remove_subtree')
        # Before the invalidations, for the reason given in :meth:`prune`.
        self._rt._refuse_stripping_the_root('remove_subtree', node)
        removed_set = {node} | set(self._rt.descendants(node))
        self._invalidate_slurs_for_removed_nodes(removed_set)
        self._invalidate_envelopes_for_removed_nodes(removed_set)
        self._invalidate_bind_memo(removed_set)
        self._rt.remove_subtree(node)
        self._invalidate_timing_cache()

    def set_instrument(self, node, instrument, include_rests: bool = False) -> None:
        """
        Set an instrument for target node(s).

        Parameters
        ----------
        node : int or list/tuple of int
            Target node(s). Single node: instrument set on that node, inherits
            to descendants. List of nodes: instrument evaluated once per node.
        instrument : Instrument, str, Pattern, or callable
            - Instrument: set directly on node, and its control names are
              registered onto the node -- afterwards the node's ``pfields``
              holds a key for every control of the SynthDef, so each one
              can be addressed and overridden individually. The keys read
              ``None`` until authored; the real default values first appear
              in the lowered event.
              If the instrument carries an ``_ensemble_family`` tag (i.e. it
              was accessed through an Ensemble family view), the ``group``
              mfield is automatically set to the family name.
            - str: raw synth reference (SynthDef name). The name is stored
              as-is and defaults are **not** materialized -- the node's
              ``pfields`` stays empty and the engine applies the SynthDef's
              own defaults at play time. Pass the object form
              (``SynthDefInstrument.from_manifest('kl_tri')``) to get them
              onto the node, or read them without assigning via that
              object's ``.pfields``.
            - Pattern: next() called once per target node
            - Callable: evaluated once per target node. It receives the
              node's DistributionContext if it has a positional parameter
              without a default (``lambda c: ...``, ``lambda c, ch=ch: ...``),
              or takes ``*args`` and has no defaulted positional parameter;
              otherwise it is called with no arguments (``lambda ch=ch: ...``,
              an uncalled ``rng.random``). A callable that this call cannot
              bind (``lambda i, n: ...``), or one with a defaulted positional
              parameter and ``*args``, raises TypeError before it is called
              on any node.

            During Pattern/callable distribution, a ``None`` result skips
            that node: its existing binding (or inheritance) is left
            untouched. This is the deliberate "leave this one alone" idiom,
            not an error.
        include_rests : bool, default=False
            When True, rest nodes are included during callable/Pattern
            distribution. By default rests are skipped, so a Pattern unrolls
            across sounding nodes only (matching ``set_pfields``). Static
            instruments (str, Instrument) always apply to every target
            regardless of this flag.

        Raises
        ------
        TypeError
            If a SynthDef name (or SynthDefInstrument-wrapped defName)
            refers to a known effect or infra def. Effect *instances*
            remain accepted: assigning an Effect to nodes automates the
            insert's parameters via ``set`` events. Also raised, before
            any node is bound, when a callable *instrument* cannot be
            distributed (see Callable above).
        ValueError
            If the instrument declares a pfield named for a key the unit
            owns or derives (``proportion``, ``tied``, ``metric_duration``,
            ``metric_onset``, ``real_onset``, ``real_duration``; ruling
            R39). With a Pattern or callable, the targets before the
            refused one stay bound.
        """
        targets = self._coerce_node_targets(node)

        # Held across the whole write: the tree door announces per node, and
        # this door resplits ONCE at the end, against the finished selection.
        with self._rt._instrument_announcements_held():
            if isinstance(instrument, str):
                _reject_fx_as_instrument(instrument)
                for n in targets:
                    self._rt.set_instrument(n, instrument)
            elif isinstance(instrument, (Instrument, Effect)):
                if not isinstance(instrument, Effect):
                    _reject_fx_as_instrument(getattr(instrument, 'defName', None))
                family = getattr(instrument, '_ensemble_family', None)
                with self._rt.batch_writes():
                    for n in targets:
                        self._rt.set_instrument(n, instrument)
                        if family is not None:
                            self._rt.set_mfields(n, group=family)
            elif ((callable(instrument) and not isinstance(instrument, _FamilyAccessor))
                    or isinstance(instrument, Pattern)):
                if not include_rests:
                    targets = [n for n in targets
                               if self._rt[n].get('proportion', 1) >= 0]
                total = len(targets)
                plan = (None if isinstance(instrument, Pattern)
                        else _context_call_plan(instrument))
                with self._rt.batch_writes():
                    for i, n in enumerate(targets):
                        if isinstance(instrument, Pattern):
                            inst = next(instrument)
                        else:
                            ctx = _build_pfield_context(
                                self, n, i, total,
                                is_rest=self._rt[n].get('proportion', 1) < 0
                            )
                            inst = _call_distributed(instrument, plan, ctx)
                        if inst is not None:
                            if isinstance(inst, str):
                                _reject_fx_as_instrument(inst)
                            elif isinstance(inst, Instrument) and not isinstance(inst, Effect):
                                _reject_fx_as_instrument(getattr(inst, 'defName', None))
                            self._rt.set_instrument(n, inst)
                            family = getattr(inst, '_ensemble_family', None)
                            if family is not None:
                                self._rt.set_mfields(n, group=family)
            else:
                raise TypeError(_instrument_shape_error(instrument))
        # An overlay splits at an instrument change (Ryan, 2026-08-31), and
        # this is where a change actually happens. Authoring and the
        # structural heal cannot cover it between them: binding a leaf moves
        # no ids and grows no leaves, so neither seam fires, and an arc drawn
        # before the binding kept a shape the ruling forbids.
        self._resplit_overlays_at_instrument_changes()
        self._report_missing_controls_under(targets)

    def set(self, node, *, inst=None, include_rests=False,
            pfields=None, mfields=None, **fields):
        """
        Set instrument, parameter fields, and meta fields in one call.

        Bare keyword fields are routed automatically: names in
        :data:`ENGINE_MFIELDS` (``strum``, ``group``, ``speaker``) go to
        meta fields, everything else goes to parameter fields. So::

            uc.set(node, inst='fd_saw', freq='F#3', amp=0.15, strum=0.2)

        is equivalent to ``set_instrument`` + ``set_pfields(freq=...,
        amp=...)`` + ``set_mfields(strum=...)``.

        Parameters
        ----------
        node : int or list/tuple of int
            Target node(s).
        inst : Instrument, str, Pattern, callable, or None, optional
            Instrument to assign (same semantics as :meth:`set_instrument`,
            including the effect-SynthDef guard).
        include_rests : bool, optional
            When True, rest nodes are included during callable/Pattern
            distribution (default is False). Applies to ``inst``
            distribution as well as pfields/mfields, so Patterns passed
            together stay aligned on the same sounding nodes.
        pfields : dict or None, optional
            Explicit parameter fields. Escape hatch: values here always go
            to pfields, even if a name collides with an engine mfield.
        mfields : dict or None, optional
            Explicit meta fields. Escape hatch: values here always go to
            mfields, even if a name collides with a SynthDef control.

        Notes
        -----
        The two hatches are safe because pfields and mfields are two
        NAMESPACES, not one dict: a pfield named ``group`` is a synth
        control the engine passes through, and the routing ``group``
        beside it is untouched. Both can be set on the same node in the
        same call and neither reads the other.
        **fields
            Auto-routed fields (see above). Values may be scalars,
            Patterns, or callables, exactly as in ``set_pfields`` /
            ``set_mfields``.
        """
        routed_mfields = {k: v for k, v in fields.items() if k in ENGINE_MFIELDS}
        routed_pfields = {k: v for k, v in fields.items() if k not in ENGINE_MFIELDS}

        if mfields:
            routed_mfields.update(mfields)
        if pfields:
            routed_pfields.update(pfields)

        with self._control_reports_held():
            if inst is not None:
                self.set_instrument(node, inst, include_rests=include_rests)
            if routed_mfields:
                self.set_mfields(node, include_rests=include_rests, **routed_mfields)
            if routed_pfields:
                self.set_pfields(node, include_rests=include_rests, **routed_pfields)

    def sparsify(self, probability, node=None, seed=None):
        """
        Randomly convert sounding leaves to rests.

        Extends the base ``TemporalUnit.sparsify`` to accept a callable
        probability that receives a ``DistributionContext`` for each candidate
        leaf, enabling parameter-aware rest decisions.

        Parameters
        ----------
        probability : float or callable
            If float, the fixed probability (0--1) of each leaf becoming
            a rest. If callable, receives a ``DistributionContext`` and returns
            True to rest the leaf.
        node : int or iterable of int, optional
            Restrict sparsification to this node's subtree leaves.
            If None, all leaves are candidates.
        seed : int, numpy.random.Generator, or None, optional
            Seed for reproducible sparsification when *probability* is a
            float. Ignored for callable probabilities (the callable makes
            the decision itself).
        """
        if not callable(probability):
            super().sparsify(probability, node, seed=seed)
            return

        import numpy as _np
        if node is None:
            targets = list(self._rt.leaf_nodes)
        else:
            seen = set()
            targets = []
            for n in self._coerce_node_targets(node):
                for leaf in self._rt.subtree_leaves(n):
                    if leaf not in seen:
                        seen.add(leaf)
                        targets.append(leaf)

        targets = [n for n in targets
                   if self._rt[n].get('proportion', 1) >= 0]

        total = len(targets)
        for i, leaf in enumerate(targets):
            ctx = _build_pfield_context(self, leaf, i, total, is_rest=False)
            if probability(ctx):
                self.make_rest(leaf)

    def get_instrument(self, node: int):
        """Resolved instrument for node (nearest ancestor with instrument)."""
        node = self._coerce_singleton_node_target(node, 'get_instrument')
        return self._rt.get_instrument(node)

    def get_pfield(self, node: int, key: str, default=None):
        """Parameter field value for node (PT only, no instrument fallback)."""
        node = self._coerce_singleton_node_target(node, 'get_pfield')
        value = self._resolve_bound_value(node, key, self._rt.get_pfield(node, key))
        return default if value is None else value

    def get_mfield(self, node: int, key: str, default=None):
        """Meta field value for node."""
        node = self._coerce_singleton_node_target(node, 'get_mfield')
        value = self._resolve_bound_value(node, key, self._rt.get_mfield(node, key))
        return default if value is None else value

    
    def clear_parameters(self, node: int = None) -> None:
        """
        Clear parameter values and intersecting overlays.
        
        Parameters
        ----------
        node : int, optional
            Node ID to clear. If None, clears all nodes and all UC overlays.

        Notes
        -----
        A cleared note no longer follows an envelope over it; the envelope
        goes on unchanged under the other notes, and is removed once it has
        none left. A slur is cut at a cleared note.
        """
        if node is None:
            self._slur_specs.clear()
            self._control_envelopes.clear()
            self._baked_envelopes.clear()
            self._envelope_records.clear()
            self._overdrawn_envelopes.clear()
            self._invalidate_bind_memo()
        else:
            node = self._coerce_singleton_node_target(node, 'clear_parameters')
            affected_nodes = {node} | set(self._rt.descendants(node))
            affected_leaves = {n for n in affected_nodes if n in self._rt.leaf_nodes}
            touched = sorted({
                v.env_id for n in affected_leaves
                for v in self._rt._rx.get_node_data(n).values()
                if type(v) is EnvelopeValue
                and v.env_id in self._control_envelopes})
            self._split_slurs_for_rests(affected_leaves)
            self._invalidate_bind_memo(affected_nodes)

        self._rt.clear_fields(node)
        if node is not None:
            self._drop_cleared_envelopes(touched)
            self._report_missing_controls(set())
    
    def _drop_cleared_envelopes(self, touched):
        """Forget the control envelopes a clearing left without a note.

        A cleared note keeps its place under the envelope and takes no value
        from it, so the curve under the others stays where it was (ruling
        R91). The unit then ends up the same whether notes are cleared one
        at a time, in any order, or all at once.
        """
        for env_id in touched:
            if any(self._envelope_targets(
                    env_id, self._control_envelopes[env_id]).values()):
                continue
            warnings.warn(
                "Control envelope removed: none of its notes follows it any more",
                RuntimeWarning, stacklevel=_klotho_caller_stacklevel())
            self._drop_control_envelope(env_id)

    def get_event_parameters(self, idx: int) -> dict:
        """
        Get all parameter values for a specific event by index.
        
        Parameters
        ----------
        idx : int
            Parametron index
            
        Returns
        -------
        dict
            Dictionary of parameter field names and values
        """
        e = self[idx]
        return {'pfields': e.pfields, 'mfields': e.mfields}
    
    def from_subtree(self, node: int) -> 'CompositionalUnit':
        """
        Create a new CompositionalUnit from a subtree of this one.
        
        Preserves PT values and instrument assignments for mapped nodes.
        Preserves envelopes/slurs that are fully contained in the subtree leaf set;
        overlays crossing subtree boundaries are discarded.
        
        Parameters
        ----------
        node : int
            The root node of the subtree to extract
            
        Returns
        -------
        CompositionalUnit
            A new CompositionalUnit containing the subtree
        """
        node = self._coerce_singleton_node_target(node, 'from_subtree')
        rt_subtree = self._rt.subtree(node, renumber=True)
        new_cu = self.__class__.from_rt(rt_subtree, beat=self.beat, bpm=self.bpm, pfields=None)
        original_subtree_nodes = [node] + list(self._rt.descendants(node))
        if list(self._rt.successors(node)):
            old_to_new_mapping = self._rt.map_parallel_nodes(
                new_cu._rt,
                self_root=node,
                other_root=new_cu._rt.root,
            )
        else:
            new_leaf = list(new_cu._rt.leaf_nodes)[0]
            old_to_new_mapping = {node: new_leaf}

        for old_node, new_node in old_to_new_mapping.items():
            old_proportion = self._rt[old_node].get('proportion')
            if old_proportion is not None and old_proportion < 0:
                new_cu.make_rest(new_node)

        self._copy_pt_node_data(new_cu, old_to_new_mapping)

        subtree_node_set = set(original_subtree_nodes)
        governing_instrument_node = self._rt._resolve_governing_instrument_node(node)
        if (governing_instrument_node is not None
            and governing_instrument_node not in subtree_node_set
            and governing_instrument_node in self._rt.node_instruments):
            new_cu._rt.set_instrument(
                new_cu._rt.root,
                self._rt.node_instruments[governing_instrument_node]
            )
        self._copy_pt_instruments(new_cu, old_to_new_mapping)

        old_leaf_set = set(self._rt.subtree_leaves(node))
        for slur_id, slur_spec in self._slur_specs.items():
            slur_leaf_set = set(slur_spec['leaf_nodes'])
            if slur_leaf_set and slur_leaf_set.issubset(old_leaf_set):
                mapped = []
                for old_leaf in slur_spec['leaf_nodes']:
                    if old_leaf in old_to_new_mapping:
                        mapped.append(old_to_new_mapping[old_leaf])
                if mapped:
                    new_cu.apply_slur(node=mapped)

        self._give_envelopes_to(new_cu, old_to_new_mapping, renumber=True)

        return new_cu
    
    def __deepcopy__(self, memo):
        """Deep-copy the unit, then REBIND its id-state observer.

        :meth:`~klotho.topos.graphs.trees.Tree.__deepcopy__` clears the
        observer deliberately, and the rule is written on
        :meth:`~klotho.topos.graphs.trees.Tree.set_id_state_observer`:
        "A clone gets NO observer: it belongs to a different owner, which
        rebinds itself." This unit IS that owner. Three routes already
        rebind -- the constructor, :meth:`copy` and :meth:`_copy_rebuild`,
        which also backs :meth:`from_subtree` -- and ``copy.deepcopy`` was
        the fourth with no rebinder, so the clone's ``_slur_specs``,
        ``_bind_memo`` and ``_control_envelopes`` stopped following their
        content. rustworkx reuses freed node ids, so a stale entry does not
        leak: it re-attaches to whatever later lands in the slot, and a slur
        reaches playback on a note that did not exist when it was drawn.

        The copy itself is the default one -- every attribute deep-copied
        into a blank instance, with *memo* seeded first so cycles and shared
        references resolve exactly as they did before. Only the rebinding is
        added.

        Written at the UNIT level, not on ``Tree``: carrying the observer
        through ``Tree.__deepcopy__`` would break the bare-tree contract that
        ``test_a_clone_carries_no_observer`` pins.
        """
        cls = self.__class__
        clone = cls.__new__(cls)
        memo[id(self)] = clone
        for key, value in self.__dict__.items():
            clone.__dict__[key] = copy.deepcopy(value, memo)
        clone._watch_tree()
        return clone

    def copy(self):
        """
        Create a deep copy of this CompositionalUnit.

        The copy preserves the original time signature (``tempus``),
        span, pfield / mfield data, instruments, envelopes, slurs, and
        internal placement (``_offset``) so that containers
        (``TemporalUnitSequence``, ``TemporalBlock``) and
        :class:`~klotho.thetos.composition.score.Score` can rebuild
        their layouts cleanly.

        Node ids are preserved (structural clone), so slur specs, envelope
        anchors, and instrument bindings carry over without remapping.
        Parameter values, instruments, and envelope objects are shared
        between the copy and the original; per-node override placement
        (inheritance structure) is preserved as-is.

        **A copy RE-ROLLS every stochastic** :class:`~klotho.thetos.parameters.bind.Bind`,
        **and scaling does not.** ``uc.copy()`` starts with an empty
        ``_bind_memo``, so a ``Bind(random.random)`` draws again; ``uc * k``,
        ``modulate_tempo`` and ``modulate_tempus`` carry the draws across
        (:meth:`_copy_bind_memo`). The asymmetry is deliberate and it will
        surprise someone, so: a copy is a fresh instance OF THE RECIPE, and
        the recipe says "a random amp per note" -- two copies of a passage
        with a random amp are meant to differ, which is the whole reason to
        write a ``Bind`` instead of a number. Scaling is a transformation of
        THIS music (Ryan, 2026-08-31: *"we simply scale the ut/uc as it is.
        No need to re-eval things."*), so the notes the composer has already
        heard are the notes that come back, only longer or shorter. If you
        want a copy that keeps the draws, scale it by one: ``uc *
        Fraction(1, 1)``. If you want a scaled unit that re-rolls, scale
        then copy.

        One wrinkle in both directions: only draws that have actually BEEN
        made are preserved, because the memo fills lazily on read. Scaling a
        unit whose Binds have never been resolved leaves both units free to
        draw independently -- there is no draw yet to keep. (Making them at
        the moment of scaling was tried and taken back: a rule that looks up
        a field the composer has not written yet was fixed too early, in the
        source as well.)

        Returns
        -------
        CompositionalUnit
            A new CompositionalUnit with identical structure, parameters,
            instruments, envelopes, and slurs.
        """
        if type(self) is not CompositionalUnit:
            return self._copy_rebuild()
        c = CompositionalUnit.__new__(CompositionalUnit)
        c._bind_memo = {}
        c._bind_active = set()
        c._type = self._type
        c._rt = self._rt.structural_clone()
        c._real_times = {}
        c._beat = self._beat
        c._bpm = self._bpm
        c._attributed = self._attributed
        c._offset = self._offset
        c._timing_dirty = True
        # a structural clone preserves node ids, so the overlays come across
        # verbatim -- a correspondence published by an earlier mirror belongs
        # to a different tree entirely and must not be followed here
        c._slur_specs = self._copy_slur_specs(follow_mirror=False)
        c._next_slur_id = self._next_slur_id
        c._control_envelopes = {}
        c._baked_envelopes = {}
        c._envelope_records = {}
        c._overdrawn_envelopes = set(self._overdrawn_envelopes)
        c._next_envelope_id = 0
        c._next_envelope_split_group = 0
        self._give_envelopes_to(c, None)
        c._mirror_id_map = None
        c._mirror_bind_targets = None
        c._watch_tree()
        return c

    def _mirror_target_map(self, follow_mirror: bool):
        """The node-id correspondence published by the last mirror, if any.

        ``None`` means "carry ids verbatim", which is right for a structural
        clone (ids preserved) and wrong for a rebuild from prolatio.
        """
        return self._mirror_id_map if follow_mirror else None

    def _copy_slur_specs(self, follow_mirror: bool = True):
        """Fresh containers for slur specs, in the mirror target's ids.

        Node ids are carried verbatim unless a :meth:`_mirror_param_state`
        has just published a correspondence for the unit being rebuilt --
        the three rebuild-from-prolatio recipes call this immediately after
        mirroring, and their destination numbers its nodes differently.
        ``index_range`` needs no recomputation: the mapping is positional, so
        a mapped leaf sits at the same index in the destination.
        """
        mapping = self._mirror_target_map(follow_mirror)
        specs = {}
        for slur_id, spec in self._slur_specs.items():
            leaves = tuple(spec['leaf_nodes']) if mapping is None else tuple(
                mapping[leaf] for leaf in spec['leaf_nodes'] if leaf in mapping
            )
            if not leaves:
                continue
            specs[slur_id] = {
                'leaf_nodes': leaves,
                'leaf_set': set(leaves),
                'index_range': tuple(spec['index_range']),
            }
        return specs

    @staticmethod
    def _translate_envelope(desc, mapping):
        """A copy of one envelope descriptor, in another unit's node ids.

        ``mapping`` is ``None`` for a structural clone, which keeps its ids.
        Returns ``None`` when the envelope has nothing left to govern there.

        The one place a descriptor is copied, so a field added to it cannot
        be carried by some copies and lost by others. ``baked_leaves`` is
        translated with the rest: in the source's ids it could never match,
        and every copied envelope read as stale (AUD-46). The Envelope is
        shared.
        """
        anchor, subset = desc["anchor_node"], desc["leaf_subset"]
        baked = desc.get("baked_leaves")
        if mapping is not None:
            if anchor not in mapping:
                return None
            anchor = mapping[anchor]
            if subset is not None:
                subset = tuple(mapping[n] for n in subset if n in mapping)
                if not subset:
                    return None
            if baked is not None:
                baked = (None if any(n not in mapping for n in baked)
                         else tuple(mapping[n] for n in baked))
        return {
            **desc,
            "pfields": list(desc["pfields"]),
            "anchor_node": anchor,
            "leaf_subset": subset,
            "curve_window": desc.get("curve_window") or (0.0, 1.0),
            "baked_leaves": baked,
        }

    def _give_envelopes_to(self, other, mapping, renumber=False):
        """Hand *other*, a copy of this unit, its envelopes and their authorship.

        ``mapping`` translates node ids (``None``: ids are unchanged).
        Envelope ids are kept, so a handle works on the copy too, unless
        ``renumber`` asks for fresh ones from *other*'s own counter.
        """
        def moved(nodes):
            return (nodes if mapping is None
                    else [mapping[n] for n in nodes if n in mapping])

        new_ids = {}
        # In the order they were drawn, which fresh ids must keep.
        handles = {}
        for store, env_id, desc in sorted(
                self._envelopes(), key=lambda e: (self._drawn_as(e[1]), e[1])):
            copied = self._translate_envelope(desc, mapping)
            if copied is None:
                continue
            control = store is self._control_envelopes
            if control:
                # Left out, so that the copy is read again at its first edit.
                copied.pop("baked_timing", None)
            new_id = env_id
            if renumber:
                new_id = other._next_envelope_id
                other._next_envelope_id += 1
            new_ids[env_id] = new_id
            (other._control_envelopes if control
             else other._baked_envelopes)[new_id] = copied
            record = self._envelope_records[env_id]
            handle = self._drawn_as(env_id)
            other._envelope_records[new_id] = {
                'handle': (handles.setdefault(handle, new_id) if renumber
                           else handle),
                'pfields': record['pfields'],
                'yields': {(n if mapping is None else mapping[n], p)
                           for n, p in record['yields']
                           if mapping is None or n in mapping},
                'cover': set(moved(record['cover'])),
                'edges': frozenset(moved(record['edges'])),
                'lacks': {k: frozenset(moved(v))
                          for k, v in record['lacks'].items()},
            }
        if mapping is not None:
            other._sign_envelope_values(other._rt.nodes, new_ids,
                                        others_live=False)
            # A part whose group had a later author brings that value to its
            # own root, and the root is that author's too.
            top = next((n for n, m in mapping.items()
                        if m == other._rt.root), None)
            top = next(iter(mapping)) if top is None else top
            above = set(self._rt.ancestors(top))
            for env_id, new_id in new_ids.items():
                other._envelope_records[new_id]['yields'].update(
                    (other._rt.root, p)
                    for n, p in self._envelope_records[env_id]['yields']
                    if n in above)
        # The counters that MINT ids travel too, or the copy could mint one of
        # these again and two unrelated envelopes would read as one.
        if not renumber:
            other._overdrawn_envelopes = set(self._overdrawn_envelopes)
        other._next_envelope_id = max(other._next_envelope_id,
                                      0 if renumber else self._next_envelope_id)
        other._next_envelope_split_group = max(other._next_envelope_split_group,
                                               self._next_envelope_split_group)
        # A note cut out alone brings its value to the new root as well.
        other._push_envelope_values_down()

    def _copy_bind_memo(self):
        """Fresh memo container, in the mirror target's ids.

        Ryan's ruling, 2026-08-31: *"we simply scale the ut/uc as it is. No
        need to re-eval things."* Scaling is a transformation of THIS music,
        so the draws a stochastic :class:`~klotho.thetos.parameters.bind.Bind`
        has already made are part of what is being scaled. Without this the
        three rebuild-from-prolatio recipes re-rolled every draw, and
        ``uc * Fraction(1, 1)`` -- an identity -- came back with different
        music (measured: an amp of 0.3238 became 0.1508).

        Unlike :meth:`_copy_slur_specs` there is no ``follow_mirror``
        argument, because there is no verbatim-id caller: :meth:`copy`
        deliberately re-rolls (see its docstring) and every other id-preserving
        route goes through ``__deepcopy__``, which carries the memo as it is.
        A source with no published correspondence therefore carries its ids
        verbatim, the same fallback the siblings use.

        A draw is dropped when its node has no target, exactly as a slur is:
        the correspondence is total over survivors, so a missing node means
        destroyed, and rustworkx reuses freed ids -- carrying such an entry
        would re-attach the draw to whatever later lands in the slot. The
        entry is shared, not rebuilt: a :class:`_BindDraw` is immutable and
        its drawn value is shared between a unit and its copies everywhere
        else too.
        """
        if not self._bind_memo:
            return {}
        targets = self._mirror_bind_targets
        if targets is None:
            return dict(self._bind_memo)
        memo = {}
        for (node, key), draw in self._bind_memo.items():
            for dst_node in targets.get(node, ()):
                memo[(dst_node, key)] = draw
        return memo

    def _copy_rebuild(self):
        """Legacy copy path: reconstruct from prolatio and remap node data.

        Kept for subclasses without their own ``copy()`` and as an
        equivalence oracle for the structural-clone fast path.
        """
        c = self.__class__(
            span     = self.span,
            tempus   = self.tempus,
            prolatio = self.prolationis,
            beat     = self.beat,
            bpm      = self.bpm,
        )
        old_to_new_mapping = self._rt.map_parallel_nodes(
            c._rt,
            self_root=self._rt.root,
            other_root=c._rt.root,
        )

        for old_node, new_node in old_to_new_mapping.items():
            old_proportion = self._rt[old_node].get('proportion')
            if old_proportion is not None and old_proportion < 0:
                if c._rt[new_node].get('proportion', 1) >= 0:
                    c.make_rest(new_node)

        self._copy_pt_node_data(c, old_to_new_mapping)
        self._copy_pt_instruments(c, old_to_new_mapping)

        for slur_id, spec in self._slur_specs.items():
            mapped_leaf_nodes = tuple(
                old_to_new_mapping[n]
                for n in spec['leaf_nodes']
                if n in old_to_new_mapping
            )
            if not mapped_leaf_nodes:
                continue
            c._slur_specs[slur_id] = {
                'leaf_nodes': mapped_leaf_nodes,
                'leaf_set': set(mapped_leaf_nodes),
                'index_range': tuple(c._selection_index_range(mapped_leaf_nodes)),
            }
        c._next_slur_id = self._next_slur_id

        self._give_envelopes_to(c, old_to_new_mapping)

        c._attributed = self._attributed  # rebuild passed every slot; restore truth
        c._offset = self._offset
        c._invalidate_timing_cache()
        return c
