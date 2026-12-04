"""F9 / ruling R39: a unit's derived keys cannot be written through any door.

Ruling R39 (Ryan, 2026-09-02): the keys a musical structure derives --
``metric_onset``/``metric_duration`` on a rhythm tree, and the real
onset/duration a temporal unit adds on top -- must be impossible to mutate
directly. A write to one has to raise, visibly; a write that is accepted and
then ignored is the exact class the ruling ends.

Doors this file covers, each one measured open before the fix:

* ``set_instrument`` registered every pfield an ``Instrument`` declared with
  no reserved-name check (``LAYER-22``). ``AF35-17`` showed the consequence
  is not cosmetic, and ``RETRO-117`` showed it reaching the lowered payload:
  an instrument declaring ``metric_duration=99.0`` lowered as
  ``[1.0, 1.0, 2.0]`` -- the tree's own timing -- and every later
  ``subdivide`` then raised tree-wide.
* ``graft_subtree`` copied a donor's field registry and instrument bindings
  raw, so a bare ``ParameterTree`` (where ``metric_duration`` is a legal
  field name) could register it on a unit.
* ``remove_fields`` popped any payload key it was given, so it could delete
  the rhythm layer's ``metric_duration`` or ``proportion`` outright.
* ``real_onset``/``real_duration`` were not reserved at all: a pfield of that
  name was accepted, showed up as an events column reading the authored value,
  and changed nothing about when the note sounds.
* A ``Kit``'s own ``pfields`` are only its default member's plus the
  selector, so a check that read them let a NON-default member declare any
  of these names. That member's defaults still reach every leaf that selects
  it (an events column, the lowered payload), and ``decompose`` then raised
  far from the cause. Every member is now checked, at any depth.

Every expected value here comes from the ruling (raise) or from hand
arithmetic on the bar, never from running the code under test.
"""

from fractions import Fraction

import pytest

from klotho.chronos.temporal_units.temporal import TemporalUnit as UT
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.instruments.base import Effect, Instrument, Kit
from klotho.thetos.parameters.parameter_tree import ParameterTree
from klotho.topos.formal_grammars import DerivationTree
from klotho.topos.graphs import Tree
from klotho.utils.playback.supersonic.converters import convert_to_sc_events

RHYTHM_KEYS = ('proportion', 'tied', 'metric_duration', 'metric_onset')
REAL_TIME_KEYS = ('real_onset', 'real_duration')
RESERVED = RHYTHM_KEYS + REAL_TIME_KEYS

QUARTER = Fraction(1, 4)


def _uc():
    return UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)


# ---------------------------------------------------------------------------
# LAYER-22 / AF35-17: the instrument door
# ---------------------------------------------------------------------------
class TestInstrumentDoorRefusesReservedPfields:
    @pytest.mark.parametrize('name', RESERVED)
    def test_unit_door_raises(self, name):
        uc = _uc()
        inst = Instrument(name='kl_saw', pfields={name: 99.0})
        with pytest.raises(ValueError, match='Illegal pfield name') as exc:
            uc.set_instrument(uc._rt.leaf_nodes[0], inst)
        assert repr(name) in str(exc.value)

    @pytest.mark.parametrize('name', RESERVED)
    def test_raw_tree_door_raises(self, name):
        uc = _uc()
        inst = Instrument(name='kl_saw', pfields={name: 99.0})
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc._rt.set_instrument(uc._rt.leaf_nodes[0], inst)

    def test_node_handle_door_raises(self):
        uc = _uc()
        inst = Instrument(name='kl_saw', pfields={'metric_duration': 99.0})
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.root.set_instrument(inst)

    def test_effect_door_raises(self):
        uc = _uc()
        fx = Effect(name='fx', pfields={'metric_onset': 0.5})
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.set_instrument(uc._rt.leaf_nodes[0], fx)

    def test_the_refusal_says_the_name_came_from_the_instrument(self):
        """The user did not type the key: their SynthDef or Instrument
        declared it. The message has to say where to look."""
        uc = _uc()
        inst = Instrument(name='my_def', pfields={'metric_duration': 1.0})
        with pytest.raises(ValueError) as exc:
            uc.set_instrument(uc._rt.leaf_nodes[0], inst)
        assert 'my_def' in str(exc.value)

    def test_a_refused_bind_registers_nothing(self):
        uc = _uc()
        leaf = uc._rt.leaf_nodes[0]
        inst = Instrument(name='kl_saw', pfields={'amp': 0.3, 'metric_duration': 99.0})
        with pytest.raises(ValueError):
            uc.set_instrument(leaf, inst)
        assert 'metric_duration' not in uc._rt.pfields
        assert 'amp' not in uc._rt.pfields

    def test_a_refused_bind_binds_nothing(self):
        uc = _uc()
        leaf = uc._rt.leaf_nodes[0]
        inst = Instrument(name='kl_saw', pfields={'metric_duration': 99.0})
        with pytest.raises(ValueError):
            uc.set_instrument(leaf, inst)
        assert uc._rt.get_instrument(leaf) is None

    def test_the_af35_17_bar_still_sums_to_one_after_a_replace(self):
        """AF35-17's reproduction: after the (now refused) bind, replacing
        leaf 0 with proportion 5 gives proportions (5, 1, 1, 1) over a 4/4
        bar -- 5/8, 1/8, 1/8, 1/8 by hand, summing to one whole note."""
        uc = _uc()
        rt = uc._rt
        with pytest.raises(ValueError):
            rt.set_instrument(rt.leaf_nodes[0],
                              Instrument(name='kl_saw', pfields={'metric_duration': 99.0}))
        rt.replace_node(rt.leaf_nodes[0], proportion=5)
        assert rt.durations == (Fraction(5, 8), Fraction(1, 8),
                                Fraction(1, 8), Fraction(1, 8))

    def test_clear_fields_cannot_reach_the_rhythm_layer(self):
        """With the hole open, ``clear_fields`` deleted ``metric_duration``
        from every node (it clears every registered storage key) and
        ``durations`` then raised KeyError."""
        uc = _uc()
        with pytest.raises(ValueError):
            uc.set_instrument(uc._rt.leaf_nodes[0],
                              Instrument(name='kl_saw', pfields={'metric_duration': 99.0}))
        uc._rt.clear_fields()
        assert uc._rt.durations == (QUARTER,) * 4


# ---------------------------------------------------------------------------
# RETRO-117: the collision reaching the lowered payload
# ---------------------------------------------------------------------------
class TestTheLoweredPayloadCannotBePoisoned:
    def _unit(self):
        return UC.from_ut(UT(span=1, tempus='4/1', prolatio=(1, 1, 2),
                             beat='1/1', bpm=60))

    def test_binding_the_retro_117_instrument_raises(self):
        uc = self._unit()
        inst = Instrument(name='collider', pfields={'metric_duration': 99.0})
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.set_instrument(uc._rt.leaf_nodes[0], inst)

    def test_no_derived_key_rides_into_the_payload(self):
        uc = self._unit()
        inst = Instrument(name='collider', pfields={'metric_duration': 99.0})
        for n in uc._rt.leaf_nodes:
            with pytest.raises(ValueError):
                uc.set_instrument(n, inst)
        payload = convert_to_sc_events(uc)
        assert payload, 'the unit should still lower'
        for ev in payload:
            assert 'metric_duration' not in ev.get('pfields', {})

    def test_a_later_subdivide_is_not_blocked(self):
        """RETRO-117: once the name was registered, every later subdivide
        anywhere in the tree raised. The unit has 3 leaves; splitting the
        first in two makes 4."""
        uc = self._unit()
        inst = Instrument(name='collider', pfields={'metric_duration': 99.0})
        with pytest.raises(ValueError):
            uc.set_instrument(uc._rt.leaf_nodes[0], inst)
        uc.subdivide(uc._rt.leaf_nodes[-1], (1, 1))
        assert len(uc._rt.leaf_nodes) == 4


# ---------------------------------------------------------------------------
# The graft door
# ---------------------------------------------------------------------------
class TestGraftDoorRefusesAReservedDonorField:
    @pytest.mark.parametrize('mode', ['replace', 'adopt'])
    def test_a_donor_pfield_named_after_a_derived_key_raises(self, mode):
        uc = _uc()
        donor = ParameterTree(1, (1, 1))
        donor.set_pfields(donor.root, metric_duration=7.0)  # legal on a bare PT
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.graft_subtree(uc._rt.leaf_nodes[0], donor, mode=mode)

    @pytest.mark.parametrize('mode', ['replace', 'adopt'])
    def test_a_donor_mfield_named_after_a_derived_key_raises(self, mode):
        uc = _uc()
        donor = ParameterTree(1, (1, 1))
        donor.set_mfields(donor.root, real_onset=7.0)
        with pytest.raises(ValueError, match='Illegal mfield name'):
            uc.graft_subtree(uc._rt.leaf_nodes[0], donor, mode=mode)

    @pytest.mark.parametrize('mode', ['replace', 'adopt'])
    def test_a_donor_instrument_declaring_a_derived_key_raises(self, mode):
        """The error names the instrument, so the user knows what to rename.

        On a bare ParameterTree, binding the instrument also registers its
        pfields, so the donor's registry holds ``metric_onset`` too. The
        instrument check therefore has to run first: otherwise the registry
        check fires and the message names only "the grafted tree"."""
        uc = _uc()
        donor = ParameterTree(1, (1, 1))
        donor.set_instrument(donor.leaf_nodes[0],
                             Instrument(name='kl_saw', pfields={'metric_onset': 5.0}))
        with pytest.raises(ValueError, match='Illegal pfield name') as raised:
            uc.graft_subtree(uc._rt.leaf_nodes[0], donor, mode=mode)
        assert "'kl_saw'" in str(raised.value)
        assert uc._rt.durations == (QUARTER,) * 4

    def test_a_refused_graft_leaves_the_unit_untouched(self):
        """Checked before anything moves: four quarter-note leaves, no
        registered field."""
        uc = _uc()
        donor = ParameterTree(1, (1, 1))
        donor.set_pfields(donor.root, metric_duration=7.0)
        with pytest.raises(ValueError):
            uc.graft_subtree(uc._rt.leaf_nodes[0], donor, mode='replace')
        assert uc._rt.durations == (QUARTER,) * 4
        assert uc._rt.pfields == []

    def test_a_clean_donor_still_grafts(self):
        """Leaf 0 (1/4) split 1:1 gives 1/8 + 1/8, the rest unchanged."""
        uc = _uc()
        donor = ParameterTree(1, (1, 1))
        donor.set_pfields(donor.root, cutoff=900.0)
        uc.graft_subtree(uc._rt.leaf_nodes[0], donor, mode='replace')
        assert uc._rt.durations == (Fraction(1, 8), Fraction(1, 8),
                                    QUARTER, QUARTER, QUARTER)
        assert 'cutoff' in uc._rt.pfields


# ---------------------------------------------------------------------------
# The delete door
# ---------------------------------------------------------------------------
class TestRemoveFieldsCannotDeleteAnotherLayersKey:
    @pytest.mark.parametrize('name', RHYTHM_KEYS)
    def test_removing_a_rhythm_key_raises(self, name):
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal field name'):
            uc._rt.remove_fields(uc._rt.leaf_nodes[0], [name])

    @pytest.mark.parametrize('name', ['metric_duration', 'proportion'])
    def test_a_refused_remove_leaves_the_payload_intact(self, name):
        uc = _uc()
        leaf = uc._rt.leaf_nodes[0]
        with pytest.raises(ValueError):
            uc._rt.remove_fields(leaf, ['amp', name])
        assert name in uc._rt[leaf]

    def test_removing_an_ordinary_field_still_works(self):
        uc = _uc()
        leaf = uc._rt.leaf_nodes[0]
        uc.set_pfields(leaf, amp=0.5)
        uc._rt.remove_fields(leaf, ['amp'])
        assert uc.get_pfield(leaf, 'amp') is None
        assert uc._rt.durations == (QUARTER,) * 4


# ---------------------------------------------------------------------------
# AF35-37's wider scope: the real onset/duration a unit adds
# ---------------------------------------------------------------------------
class TestRealTimeKeysAreReservedOnAUnit:
    @pytest.mark.parametrize('name', REAL_TIME_KEYS)
    def test_set_pfields_raises(self, name):
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.set_pfields(uc._rt.leaf_nodes[0], **{name: 99.0})

    @pytest.mark.parametrize('name', REAL_TIME_KEYS)
    def test_set_mfields_raises(self, name):
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal mfield name'):
            uc.set_mfields(uc._rt.leaf_nodes[0], **{name: 99.0})

    @pytest.mark.parametrize('name', REAL_TIME_KEYS)
    def test_register_pfields_raises(self, name):
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc._rt.register_pfields([name])

    def test_constructor_pfields_raise(self):
        with pytest.raises(ValueError, match='Illegal pfield name'):
            UC(tempus='4/4', prolatio=(1, 1), pfields={'real_onset': 1.0})

    def test_a_refused_write_leaves_no_events_column_and_the_timing_alone(self):
        """Before: the column read 99.0 while the note still started at 0.
        By hand at quarter = 60 bpm the four onsets are 0, 1, 2, 3 s."""
        uc = _uc()
        with pytest.raises(ValueError):
            uc.set_pfields(uc._rt.leaf_nodes[0], real_onset=99.0)
        events = uc.events
        assert list(events['start']) == [0.0, 1.0, 2.0, 3.0]
        assert 'real_onset' not in uc._rt.pfields

    def test_the_unit_view_still_reads_real_time(self):
        """``uc[1]`` is the second event: onset 1 s, one quarter = 1 s."""
        uc = _uc()
        assert uc[1]['real_onset'] == 1.0
        assert uc[1]['real_duration'] == 1.0


class TestNothingChangesWhereThereIsNoOtherLayer:
    """A bare ParameterTree carries no rhythm and no real time, so none of
    these names collides with anything there."""

    @pytest.mark.parametrize('name', RESERVED)
    def test_a_bare_parameter_tree_binds_such_an_instrument(self, name):
        pt = ParameterTree(1, (1, 1))
        pt.set_instrument(pt.root, Instrument(name='kl_saw', pfields={name: 1.0}))
        assert name in pt.pfields

    @pytest.mark.parametrize('name', RESERVED)
    def test_a_bare_parameter_tree_removes_such_a_field(self, name):
        pt = ParameterTree(1, (1, 1))
        pt.set_pfields(pt.root, **{name: 1.0})
        pt.remove_fields(pt.root, [name])
        assert pt.get_pfield(pt.root, name) is None


# ---------------------------------------------------------------------------
# UC.from_tree: a source tree's derived keys are not carried over
# ---------------------------------------------------------------------------
def _two_leaf_source(kind, **leaf_data):
    """A two-leaf source tree whose first leaf carries ``leaf_data``."""
    if kind == 'tree':
        tree = Tree(1, (1, 1))
        tree.set_node_data(tree.leaf_nodes[0], **leaf_data)
        return tree
    tree = DerivationTree('t', [DerivationTree('a'), DerivationTree('b')])
    tree.leaves()[0].data.update(leaf_data)
    return tree


class TestFromTreeSkipsEveryKeyTheUnitDerives:
    """``UC.from_tree`` rebuilds the rhythm, and with it the timing, from the
    source's proportions and its own tempo arguments, so a timing value
    stored on a source node means nothing in the new unit. It already skipped
    ``metric_*``; ``real_onset``/``real_duration`` are derived by the unit in
    the same way and must be skipped in the same way -- not copied as a
    meta-field (before R39: an events column that moved no note) and not
    turned into a "choose a different field name" error for a name the user
    never chose as a field.

    By hand: two leaves of proportion 1 under a root with no proportion give
    tempus 2/4 at denom 4; at quarter = 60 bpm each leaf is one quarter,
    1 s, starting at 0 s and 1 s."""

    @pytest.mark.parametrize('kind', ('tree', 'derivation'))
    @pytest.mark.parametrize('name', REAL_TIME_KEYS)
    def test_a_source_node_with_a_real_time_key_converts(self, kind, name):
        src = _two_leaf_source(kind, **{name: 0.25, 'chord': 'Cmaj'})
        uc = UC.from_tree(src, denom=4, beat='1/4', bpm=60)
        leaf = uc._rt.leaf_nodes[0]
        assert uc.get_mfield(leaf, 'chord') == 'Cmaj'
        assert name not in uc._rt.mfield_names
        assert name not in uc._rt.pfields
        assert name not in uc.events.columns
        assert list(uc.events['start']) == [0.0, 1.0]
        assert uc[0]['real_onset'] == 0.0
        assert uc[0]['real_duration'] == 1.0

    def test_metric_and_real_time_keys_are_skipped_alike(self):
        """One rule for every key the unit derives or the rhythm owns."""
        src = _two_leaf_source(
            'tree', metric_duration=Fraction(7, 8), metric_onset=Fraction(3, 8),
            real_onset=0.25, real_duration=5.0, tied=True, chord='Cmaj')
        uc = UC.from_tree(src, denom=4, beat='1/4', bpm=60)
        leaf = uc._rt.leaf_nodes[0]
        for name in RHYTHM_KEYS + REAL_TIME_KEYS:
            assert name not in uc._rt.mfield_names, name
            assert name not in uc._rt.pfields, name
        assert uc.get_mfield(leaf, 'chord') == 'Cmaj'
        assert uc._rt[leaf]['metric_duration'] == QUARTER
        assert uc._rt[leaf]['metric_onset'] == 0
        assert list(uc.events['start']) == [0.0, 1.0]
        assert list(uc.events['dur']) == [1.0, 1.0]

    def test_the_leaf_rebuild_split_is_the_from_tree_split_less_real_time(self):
        """Pins the comment on ``_NON_PAYLOAD_KEYS`` (rhythm_tree.py): a
        rebuilt leaf drops the rhythm's four keys plus ``label``/``meta``;
        ``from_tree`` drops every key the unit reserves plus ``label``/``meta``,
        which is that set plus ``real_onset``/``real_duration``. The comment
        once called the two "the same split"; that stopped being true when
        R39 reserved the real-time keys. Expected sets are R39's list, typed
        out at the top of this file, not read from the code."""
        from klotho.chronos.rhythm_trees.rhythm_tree import _NON_PAYLOAD_KEYS
        bookkeeping = {'label', 'meta'}
        assert _NON_PAYLOAD_KEYS == set(RHYTHM_KEYS) | bookkeeping
        uc = _uc()
        assert uc._rt._param_layer.reserved_keys(uc._rt) == set(RESERVED)
        assert (set(RESERVED) | bookkeeping) - _NON_PAYLOAD_KEYS == set(REAL_TIME_KEYS)


# ---------------------------------------------------------------------------
# T04r (review round 3, D1): every member of a Kit, not only the default one
# ---------------------------------------------------------------------------
def _kit(name, value=99.0):
    """A two-member kit whose NON-default member 'hit2' declares *name*.

    The member key ('hit2') and its instrument name ('my_hit_def') differ on
    purpose, so a message can be checked for the member it names."""
    return Kit({
        'hit1': Instrument(name='kl_hit', pfields={'amp': 0.1}),
        'hit2': Instrument(name='my_hit_def', pfields={'amp': 0.1, name: value}),
    })


def _bind_and_select_member_two(uc, kit):
    """Bind *kit* at the root and select its 'hit2' member on leaf 1.

    A refusal (the fixed behaviour) is swallowed so the caller can look at
    the unit afterwards; on the unfixed code both writes go through."""
    try:
        uc.set_instrument(uc._rt.root, kit)
        uc.set_pfields(uc._rt.leaf_nodes[1], voice='hit2')
    except ValueError:
        pass


class TestEveryKitMemberIsChecked:
    """A Kit's own ``pfields`` are its default member's plus the selector,
    but at assembly every member's defaults reach the events of the leaves
    that select it. Measured before this fix: a member declaring
    ``real_onset=99.0`` bound without complaint, the leaf selecting it showed
    a ``real_onset`` column reading 99.0 on a note that starts at 1 s, and
    ``decompose`` then raised "Illegal pfield name(s) ['real_onset']" with no
    word of the kit."""

    @pytest.mark.parametrize('name', RESERVED)
    def test_a_non_default_member_declaring_a_reserved_key_is_refused(self, name):
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal pfield name') as exc:
            uc.set_instrument(uc._rt.root, _kit(name))
        assert repr(name) in str(exc.value)

    def test_the_refusal_names_the_member_that_declared_it(self):
        uc = _uc()
        with pytest.raises(ValueError) as exc:
            uc.set_instrument(uc._rt.root, _kit('real_onset'))
        assert "'hit2'" in str(exc.value)

    def test_a_member_of_a_nested_kit_is_refused(self):
        inner = Kit({'x': Instrument(name='x', pfields={'amp': 0.1}),
                     'y': Instrument(name='y', pfields={'metric_onset': 0.5})})
        outer = Kit({'p': Instrument(name='p', pfields={'amp': 0.1}), 'q': inner})
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal pfield name') as exc:
            uc.set_instrument(uc._rt.root, outer)
        assert "'y'" in str(exc.value)

    def test_the_tree_door_refuses_it(self):
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc._rt.set_instrument(uc._rt.root, _kit('metric_duration'))

    def test_the_node_handle_door_refuses_it(self):
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.root.set_instrument(_kit('real_duration'))

    def test_a_refused_kit_binds_and_registers_nothing(self):
        uc = _uc()
        with pytest.raises(ValueError):
            uc.set_instrument(uc._rt.root, _kit('real_onset'))
        assert uc._rt.get_instrument(uc._rt.root) is None
        assert uc._rt.pfields == []

    def test_no_events_column_reads_a_members_real_onset(self):
        """By hand at quarter = 60 bpm the four notes start at 0, 1, 2, 3 s,
        and no column called real_onset can exist beside them."""
        uc = _uc()
        _bind_and_select_member_two(uc, _kit('real_onset'))
        events = uc.events
        assert 'real_onset' not in events.columns
        assert list(events['start']) == [0.0, 1.0, 2.0, 3.0]

    def test_no_lowered_event_carries_a_members_real_onset(self):
        uc = _uc()
        _bind_and_select_member_two(uc, _kit('real_onset'))
        payload = convert_to_sc_events(uc)
        assert payload, 'the unit should still lower'
        for ev in payload:
            assert 'real_onset' not in ev.get('pfields', {})

    def test_decompose_is_not_poisoned_by_a_kit_member(self):
        """Review round 3's failure: decompose forwarded the member default
        into each new unit's ``set_pfields`` (and, before R39 reserved the
        name, registered it there). Four quarters decomposed with prolatio
        (1, 1) give four units, none with a real_onset field."""
        from klotho.chronos.temporal_units.algorithms import decompose
        uc = _uc()
        _bind_and_select_member_two(uc, _kit('real_onset'))
        units = list(decompose(uc, prolatio=(1, 1)))
        assert len(units) == 4
        for unit in units:
            assert 'real_onset' not in unit._rt.pfields

    @pytest.mark.parametrize('mode', ['replace', 'adopt'])
    def test_a_donor_kit_member_declaring_a_reserved_key_is_refused(self, mode):
        """Legal on the bare ParameterTree donor (no rhythm there); refused
        when grafted onto a unit, naming the member, with the unit's four
        quarters untouched."""
        uc = _uc()
        donor = ParameterTree(1, (1, 1))
        donor.set_instrument(donor.leaf_nodes[0], _kit('metric_onset'))
        with pytest.raises(ValueError, match='Illegal pfield name') as exc:
            uc.graft_subtree(uc._rt.leaf_nodes[0], donor, mode=mode)
        assert "'hit2'" in str(exc.value)
        assert uc._rt.durations == (QUARTER,) * 4

    def test_a_kit_whose_selector_is_a_reserved_name_is_refused(self):
        uc = _uc()
        kit = Kit({'a': Instrument(name='a', pfields={'amp': 0.1})},
                  selector='proportion')
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.set_instrument(uc._rt.root, kit)

    def test_a_clean_kit_still_binds(self):
        """Registry by the Kit's own spec: the default member's pfields
        ('amp') plus the selector ('voice')."""
        uc = _uc()
        kit = Kit({'a': Instrument(name='a', pfields={'amp': 0.1}),
                   'b': Instrument(name='b', pfields={'amp': 0.2, 'cutoff': 900.0})})
        uc.set_instrument(uc._rt.root, kit)
        assert uc._rt.get_instrument(uc._rt.root) is kit
        assert sorted(uc._rt.pfields) == ['amp', 'voice']

    def test_a_bare_parameter_tree_binds_such_a_kit(self):
        pt = ParameterTree(1, (1, 1))
        kit = _kit('metric_duration')
        pt.set_instrument(pt.root, kit)
        assert pt.get_instrument(pt.root) is kit


# ---------------------------------------------------------------------------
# T04r (review round 3, D2 and a nit): what the documentation says
# ---------------------------------------------------------------------------
class TestTheDocumentationMatchesTheDoors:
    def test_the_preserve_helper_no_longer_calls_set_instrument_unchecked(self):
        """``_param_keys_to_preserve``'s docstring said set_instrument was
        "the one registration door with no reserved-name check". After R39
        every registration door checks, so that sentence is false."""
        from klotho.thetos.composition.compositional import CompositionalTree
        doc = ' '.join(CompositionalTree._param_keys_to_preserve.__doc__.split())
        assert 'registration door with no reserved-name check' not in doc

    def test_remove_fields_refuses_an_mfield_storage_key(self):
        """``'@mf:x'`` is how mfield ``x`` is stored, not a field name; every
        other door refuses that prefix, and so does remove_fields. The mfield
        survives the refused call."""
        pt = ParameterTree(1, (1, 1))
        pt.set_mfields(pt.root, x=1)
        with pytest.raises(ValueError, match="'@mf:'"):
            pt.remove_fields(pt.root, ['@mf:x'])
        assert pt.get_mfield(pt.root, 'x') == 1

    def test_remove_fields_by_the_plain_name_still_removes_the_mfield(self):
        pt = ParameterTree(1, (1, 1))
        pt.set_mfields(pt.root, x=1)
        pt.remove_fields(pt.root, ['x'])
        assert pt.get_mfield(pt.root, 'x') is None

    def test_the_remove_fields_docstring_states_the_storage_key_refusal(self):
        from klotho.thetos.parameters.parameter_tree import ParameterLayer
        assert '@mf:' in ParameterLayer.remove_fields.__doc__


# ---------------------------------------------------------------------------
# The member walk runs once per instrument OBJECT, so a kit equal by value
# must not inherit another kit's pass. Kit equality compares only the name
# and its own pfields (default member + selector), so these two are equal.
# ---------------------------------------------------------------------------
def _clean_and_poisoned_twins():
    clean = Kit({'hit1': Instrument(name='kl_hit', pfields={'amp': 0.1}),
                 'hit2': Instrument(name='my_hit_def', pfields={'amp': 0.1})})
    poisoned = _kit('real_onset')
    return clean, poisoned


class TestAPassIsNotInheritedByAnEqualKit:
    def test_the_twins_compare_equal(self):
        """The premise of this class: if this ever fails, the other tests
        here stop testing identity and need a new pair."""
        clean, poisoned = _clean_and_poisoned_twins()
        assert clean == poisoned

    def test_binding_the_poisoned_twin_after_the_clean_one_is_refused(self):
        clean, poisoned = _clean_and_poisoned_twins()
        uc = _uc()
        uc.set_instrument(uc._rt.leaf_nodes[0], clean)
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.set_instrument(uc._rt.leaf_nodes[1], poisoned)

    def test_a_pattern_of_the_twins_is_refused_at_the_poisoned_one(self):
        from klotho.topos.collections.sequences import Pattern
        clean, poisoned = _clean_and_poisoned_twins()
        uc = _uc()
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.set_instrument(uc._rt.leaf_nodes, Pattern([clean, poisoned]))

    @pytest.mark.parametrize('poisoned_first', [False, True])
    def test_a_donor_carrying_both_twins_is_refused(self, poisoned_first):
        """Both binding orders: a dedup keyed by value keeps one twin, the
        first or the last depending on how it is written, so only both
        orders together show that neither twin is dropped."""
        clean, poisoned = _clean_and_poisoned_twins()
        uc = _uc()
        donor = ParameterTree(1, (1, 1))
        first, second = (poisoned, clean) if poisoned_first else (clean, poisoned)
        donor.set_instrument(donor.leaf_nodes[0], first)
        donor.set_instrument(donor.leaf_nodes[1], second)
        with pytest.raises(ValueError, match='Illegal pfield name'):
            uc.graft_subtree(uc._rt.leaf_nodes[0], donor, mode='replace')
