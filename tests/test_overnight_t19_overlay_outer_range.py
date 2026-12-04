"""F32 (ruling R87): self-repair never takes an overlay past its drawn outer range.

R87, as Ryan clarified it on 2026-09-12: the outer range is STRUCTURAL -- the
stretch of tree the overlay was drawn over. A heal may follow its notes when
they move, absorb leaves grown inside it, and re-slope when a proportion
changes the seconds it occupies. What it may not do is take in tree it was
never drawn over (decisions.md D4).

The probe this file records, run before any edit (2026-12-04, at bb3b9c1):

* graft_subtree at the first and at the last member (replace and adopt),
  subdivide and add_child on the first and last member, insert_child directly
  before and directly after the range, and the preserved-family ``insert``
  before and after it all stay inside the range, for the slur and for the
  control envelope. Those are the guards in ``TestTheEdgeDoorsStayInside``.
* ``move_subtree`` did NOT, for the control envelope: a note the composer
  never selected and the move never carried, left between two carried
  members, was admitted and had its value overwritten by the envelope
  (``TestTheMoveDoorForTheControlEnvelope``). The slur half refuses that note
  since SLUR-A2 (contract row F20); the envelope half did not.
* A baked (``control=False``) envelope keeps no state, so nothing heals it and
  nothing can carry it past its range (``TestTheBakedEnvelope``).

NOT guarded here, because it is not ruled: the slur's tie snap also takes in a
note outside the arc -- when a tied first member becomes the continuation of a
note before it (``insert_child`` in front of it, ``move_subtree``,
``make_sounding`` of the rest before it, or setting ``tied`` on it). Read
literally, R87 forbids that; read through the tie charter (a tie group is one
sound) it keeps the legato the composer drew. ``apply_slur``'s Notes call it
open, and tests/test_slur_contiguity_recheck.py pins today's behaviour.

Every expected value is derived by hand from the tree layout and the rule,
never by running the heal.
"""
import warnings
from fractions import Fraction

import pytest

from klotho.chronos import RhythmTree
from klotho.dynatos import Envelope
from klotho.thetos import CompositionalUnit as UC


RAMP = Envelope([0.0, 1.0])
DEFAULT_AMP = 0.1


def _quiet(fn, *args, **kwargs):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        return fn(*args, **kwargs)


# --------------------------------------------------------------------------
# The door that reproduced: move_subtree, control envelope
# --------------------------------------------------------------------------
#
# prolatio (1, (1, (1, 1)), 1, 1, 1) under 4/4, beat 1/4, bpm 60 numbers
# depth-first: root 0, leaf 1, interior 2 holding leaves 3 and 4, then leaves
# 5, 6, 7. The envelope is drawn over 1, 3, 4, 5 -- four adjacent notes -- so
# its range is those four notes and node 2 (wholly covered). 6 and 7 are
# outside it.
#
# ``move_subtree(2, 7)`` re-parents 2 under leaf 7. The root then holds four
# beats, 1, 5, 6, 7, each 1 s; 7 holds only 2, and 2 holds 3 and 4, 0.5 s
# each. Leaf order (1, 5, 6, 3, 4); onsets 1: 0.0, 5: 1.0, 6: 2.0, 3: 3.0,
# 4: 3.5, and 4 ends at 4.0.
#
# The move CARRIED 3 and 4. It did not carry 6, and 6 is not new: the
# composer saw it and left it out, and the move merely left it between notes
# they did select. Under R87 the envelope keeps its own four notes, wherever
# they now sit, and 6 stays outside it -- exactly what the slur half does for
# the same edit (tests/test_slur_contiguity_recheck.py).
#
# The ramp re-slopes across its own notes (a structural edit moved them, which
# is the overlay working): from 1's onset 0.0 to 4's end 4.0, so a 0 -> 1 line
# reads 0/4, 1/4, 3/4 and 3.5/4 at 1, 5, 3, 4.

MOVE_PROLATIO = (1, (1, (1, 1)), 1, 1, 1)
DRAWN = (1, 3, 4, 5)
LEFT_OUT = 6
EXPECTED_TARGETS = [1, 5, 3, 4]
EXPECTED_RAMP = {1: 0.0, 5: 0.25, 3: 0.75, 4: 0.875}


def _move_scenario(control=True):
    uc = UC(tempus='4/4', prolatio=MOVE_PROLATIO, beat='1/4', bpm=60,
            pfields={'amp': DEFAULT_AMP})
    # preconditions: the hand derivation above depends on this numbering
    assert tuple(uc._rt.leaf_nodes) == (1, 3, 4, 5, 6, 7)
    assert uc._rt.parent(3) == 2 and uc._rt.parent(4) == 2
    uc.apply_envelope(RAMP, 'amp', node=list(DRAWN), control=control)
    assert uc.get_pfield(LEFT_OUT, 'amp') == pytest.approx(DEFAULT_AMP), (
        'precondition: the left-out note was never written')
    _quiet(uc._rt.move_subtree, 2, 7)
    assert tuple(uc._rt.leaf_nodes) == (1, 5, 6, 3, 4), (
        'precondition: the move reorders the leaves as derived by hand')
    return uc


class TestTheMoveDoorForTheControlEnvelope:

    def test_the_left_out_note_is_not_a_playback_target(self):
        uc = _move_scenario()
        (entry,) = uc.resolved_control_envelopes()
        assert entry['target_nodes'] == EXPECTED_TARGETS, (
            f'note {LEFT_OUT} was never under the envelope, and the move did '
            f'not carry it, yet the envelope now drives it: {entry}')

    def test_the_stored_descriptor_names_only_drawn_notes(self):
        uc = _move_scenario()
        (desc,) = uc._control_envelopes.values()
        assert LEFT_OUT not in (desc['leaf_subset'] or ()), desc['leaf_subset']

    def test_the_left_out_note_keeps_its_own_value(self):
        uc = _move_scenario()
        assert uc.get_pfield(LEFT_OUT, 'amp') == pytest.approx(DEFAULT_AMP), (
            'the rebake wrote the envelope onto a note it was never drawn over')

    def test_a_later_envelope_on_the_left_out_note_is_not_an_overlap(self):
        # The overlap refusal exists for two live envelopes driving ONE note.
        # 6 is under no envelope, so a control envelope of its own is legal.
        uc = _move_scenario()
        uc.apply_envelope(RAMP, 'amp', node=LEFT_OUT, control=True)

    def test_the_slur_and_the_envelope_heal_the_move_to_the_same_notes(self):
        # One musical question, one answer: the slur over the same four notes
        # splits around 6 (F20); the envelope must cover the same notes.
        uc = UC(tempus='4/4', prolatio=MOVE_PROLATIO, beat='1/4', bpm=60,
                pfields={'amp': DEFAULT_AMP})
        uc.apply_slur(node=list(DRAWN))
        uc.apply_envelope(RAMP, 'amp', node=list(DRAWN), control=True)
        _quiet(uc._rt.move_subtree, 2, 7)
        slurred = {n for spec in uc._slur_specs.values()
                   for n in spec['leaf_nodes']}
        (entry,) = uc.resolved_control_envelopes()
        assert set(entry['target_nodes']) == slurred == set(EXPECTED_TARGETS)

    # -- guards: the fix must not over-refuse or restart the gesture ---------

    def test_the_envelope_still_ramps_across_its_own_notes(self):
        uc = _move_scenario()
        got = {n: uc.get_pfield(n, 'amp') for n in EXPECTED_RAMP}
        assert got == pytest.approx(EXPECTED_RAMP)

    def test_a_note_the_move_places_inside_a_covered_group_still_joins(self):
        # Moved-in music joins (the ruling GROWTH_DOORS in
        # test_overlay_absorb_policy.py cites): root 0, leaf 1, node 2 holding
        # 3 and 4, then 5 and 6. The envelope covers 1, 3, 4, 5, so node 2 is
        # wholly inside its range. Moving 6 under 2 puts it after 4 (child
        # order is ascending id): leaves 1, 3, 4, 6, 5. 6 is now part of a
        # group the envelope covers entirely, strictly between its notes --
        # inside the range, so it joins, as it does for the slur.
        uc = UC(tempus='4/4', prolatio=(1, (1, (1, 1)), 1, 1), beat='1/4',
                bpm=60, pfields={'amp': DEFAULT_AMP})
        assert tuple(uc._rt.leaf_nodes) == (1, 3, 4, 5, 6)
        uc.apply_envelope(RAMP, 'amp', node=[1, 3, 4, 5], control=True)
        _quiet(uc._rt.move_subtree, 6, 2)
        assert tuple(uc._rt.leaf_nodes) == (1, 3, 4, 6, 5)
        (entry,) = uc.resolved_control_envelopes()
        assert entry['target_nodes'] == [1, 3, 4, 6, 5]


class TestTheBakedEnvelope:

    def test_a_baked_envelope_never_reaches_the_left_out_note(self):
        # A bake writes values once and keeps no descriptor, so no heal can
        # carry it anywhere: after the same move, 6 still reads its own value.
        uc = _move_scenario(control=False)
        assert uc.get_pfield(LEFT_OUT, 'amp') == pytest.approx(DEFAULT_AMP)


# --------------------------------------------------------------------------
# Guards: the edge doors the row names stay inside the range
# --------------------------------------------------------------------------
#
# Five beats under 5/4, leaves 1..5, every leaf tagged by an mfield that
# travels with its node data through any renumbering (a new leaf inherits the
# root's empty tag; growth under a leaf inherits that leaf's tag). Both
# overlays are drawn over 2, 3, 4 (tags b, c, d); 1 and 5 (tags a, e) are
# outside the range on either side. Whatever an edge door does, no member of
# either overlay may carry tag a or e, and no NEW note (empty tag) placed
# beside the range may become a member.

TAGS = {1: 'a', 2: 'b', 3: 'c', 4: 'd', 5: 'e'}
RANGE_TAGS = {'b', 'c', 'd'}


def _edge_unit():
    uc = UC(tempus='5/4', prolatio=(1, 1, 1, 1, 1), beat='1/4', bpm=60,
            pfields={'amp': DEFAULT_AMP}, mfields={'tag': ''})
    assert tuple(uc._rt.leaf_nodes) == (1, 2, 3, 4, 5)
    for node, tag in TAGS.items():
        uc.set_mfields(node, tag=tag)
    uc.apply_slur(node=[2, 3, 4])
    uc.apply_envelope(RAMP, 'amp', node=[2, 3, 4], control=True)
    return uc


def _member_tags(uc):
    slur = [uc.get_mfield(n, 'tag') for spec in uc._slur_specs.values()
            for n in spec['leaf_nodes']]
    env = [uc.get_mfield(n, 'tag') for entry in uc.resolved_control_envelopes()
           for n in entry['target_nodes']]
    return slur, env


def _graft(uc, node, mode):
    return uc.graft_subtree(
        node, RhythmTree(meas='1/4', subdivisions=(1, 1, 1)), mode=mode)


EDGE_DOORS = [
    ('graft first member, replace', lambda uc: _graft(uc, 2, 'replace')),
    ('graft last member, replace', lambda uc: _graft(uc, 4, 'replace')),
    ('graft first member, adopt', lambda uc: _graft(uc, 2, 'adopt')),
    ('graft last member, adopt', lambda uc: _graft(uc, 4, 'adopt')),
    ('subdivide first member', lambda uc: uc.subdivide(2, (1, 1))),
    ('subdivide last member', lambda uc: uc.subdivide(4, (1, 1))),
    ('add_child on first member', lambda uc: uc._rt.add_child(2, proportion=1)),
    ('add_child on last member', lambda uc: uc._rt.add_child(4, proportion=1)),
    # root index 1 is directly before the first member, index 4 directly
    # after the last one
    ('insert_child before the range',
     lambda uc: uc._rt.insert_child(0, 1, proportion=1)),
    ('insert_child after the range',
     lambda uc: uc._rt.insert_child(0, 4, proportion=1)),
    # the preserved family addresses the decomposed surface: event 1 is the
    # first member, event 4 the note after the last
    ('insert event before the range',
     lambda uc: uc._rt.insert(1, Fraction(1, 4))),
    ('insert event after the range',
     lambda uc: uc._rt.insert(4, Fraction(1, 4))),
]


@pytest.mark.parametrize('door, edit', EDGE_DOORS,
                         ids=[d for d, _ in EDGE_DOORS])
class TestTheEdgeDoorsStayInside:

    def test_no_slur_member_lies_outside_the_drawn_range(self, door, edit):
        uc = _edge_unit()
        _quiet(edit, uc)
        slur, _ = _member_tags(uc)
        assert slur, 'precondition: the arc survives, so the check is not vacuous'
        assert set(slur) <= RANGE_TAGS, (door, slur)

    def test_no_envelope_target_lies_outside_the_drawn_range(self, door, edit):
        uc = _edge_unit()
        _quiet(edit, uc)
        _, env = _member_tags(uc)
        assert env, 'precondition: the envelope survives, so the check is not vacuous'
        assert set(env) <= RANGE_TAGS, (door, env)
