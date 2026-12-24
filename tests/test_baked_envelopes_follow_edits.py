"""An envelope written into the notes is still a curve over the passage: when an
edit moves the notes, the curve is read again where they now are, and whatever
the composer wrote by hand since then stays.

Docket: AF2-2, AF35-2, ENV-21, AF35-5, ENV-14 (criterion F28, rulings R88 and
R89). The passage throughout is a 4/4 bar at 60, four seconds, under a straight
line from 0 to 1, so a note's value is its onset divided by four.
"""

import copy
from fractions import Fraction as F

import pytest

from klotho.dynatos import Envelope
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.parameters.bind import Bind

LINE = Envelope([0, 1], times=[1])
both_modes = pytest.mark.parametrize('control', [False, True], ids=['baked', 'control'])


def _bar(prolatio=(1, 1, 1, 1), **kw):
    return UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60, **kw)


def _amps(uc):
    return [round(e.pfields['amp'], 6) if e.pfields.get('amp') is not None else None for e in uc]


def _drawn(control, prolatio=(1, 1, 1, 1), env=LINE, **kw):
    uc = _bar(prolatio, **kw)
    handle = uc.apply_envelope(env, 'amp', node=uc._rt.root, control=control)
    return uc, handle


# --- it follows the edit ------------------------------------------------------

def _scale(uc):
    uc._rt.scale(0, 3)                     # 3 1 1 1: onsets 0, 2, 2 2/3, 3 1/3


def _reweigh(uc):
    uc._rt.set_node_data(uc._rt.leaf_nodes[0], proportion=3)


def _split_first(uc):
    uc.subdivide(uc._rt.leaf_nodes[0], (1, 1))


def _split_first_on_the_tree(uc):
    uc._rt.subdivide(uc._rt.leaf_nodes[0], (1, 1))


def _drop_last(uc):
    uc.prune(uc._rt.leaf_nodes[-1])        # three notes fill the bar


def _new_note_first(uc):
    uc._rt.insert_child(uc._rt.root, 0, proportion=1)     # five notes


EDITS = {
    'scale': (_scale, [0, 1 / 2, 2 / 3, 5 / 6]),
    'proportion': (_reweigh, [0, 1 / 2, 2 / 3, 5 / 6]),
    'subdivide': (_split_first, [0, 1 / 8, 1 / 4, 1 / 2, 3 / 4]),
    'subdivide on the tree': (_split_first_on_the_tree, [0, 1 / 8, 1 / 4, 1 / 2, 3 / 4]),
    'remove': (_drop_last, [0, 1 / 3, 2 / 3]),
    'insert': (_new_note_first, [0, 1 / 5, 2 / 5, 3 / 5, 4 / 5]),
}


@both_modes
@pytest.mark.parametrize('edit', EDITS, ids=list(EDITS))
def test_the_curve_is_read_again_where_the_notes_now_are(edit, control):
    change, expected = EDITS[edit]
    uc, _ = _drawn(control)
    assert _amps(uc) == [0, 0.25, 0.5, 0.75]
    change(uc)
    assert _amps(uc) == pytest.approx(expected, abs=1e-6)


@both_modes
def test_a_grafted_figure_takes_the_curve(control):
    from klotho.chronos import RhythmTree
    uc, _ = _drawn(control)
    uc._rt.graft_subtree(uc._rt.leaf_nodes[3], RhythmTree(meas='1/4', subdivisions=(1, 1)))
    assert _amps(uc) == pytest.approx([0, 0.25, 0.5, 0.75, 0.875], abs=1e-6)


@both_modes
def test_edits_in_a_row_agree_with_drawing_on_the_final_rhythm(control):
    uc, _ = _drawn(control)
    _split_first(uc)
    _scale(uc)
    _drop_last(uc)
    fresh = _bar(uc.prolationis)
    fresh.apply_envelope(LINE, 'amp', node=fresh._rt.root, control=control)
    assert _amps(uc) == pytest.approx(_amps(fresh), abs=1e-6)


def test_an_envelope_over_part_of_the_bar_stays_on_that_part():
    uc = _bar(pfields={'amp': 9})
    a, b, c, d = uc._rt.leaf_nodes
    uc.apply_envelope(LINE, 'amp', node=[b, c])
    assert _amps(uc) == [9, 0, 0.5, 9]
    uc.subdivide(b, (1, 1))
    assert _amps(uc) == [9, 0, 0.25, 0.5, 9]
    uc._rt.insert_child(uc._rt.root, 0, proportion=1)          # outside it
    assert _amps(uc) == [9, 9, 0, 0.25, 0.5, 9]


def test_an_edit_that_moves_nothing_under_it_writes_nothing():
    uc = _bar(((1, (1, 1)), (1, (1, 1))))
    first, second = uc._rt.successors(uc._rt.root)
    uc.apply_envelope(LINE, 'amp', node=first)
    before = _amps(uc)[:2]
    uc.subdivide(uc._rt.subtree_leaves(second)[0], (1, 1, 1))
    assert _amps(uc)[:2] == before == [0, 0.5]


# --- last author wins -----------------------------------------------------------

@both_modes
def test_a_note_written_by_hand_since_keeps_its_value(control):
    uc, _ = _drawn(control)
    uc.set_pfields(uc._rt.leaf_nodes[2], amp=0.99)
    _scale(uc)
    assert _amps(uc) == pytest.approx([0, 1 / 2, 0.99, 5 / 6], abs=1e-6)


@both_modes
def test_a_hand_written_value_equal_to_the_curve_is_still_hand_written(control):
    uc, _ = _drawn(control)
    uc.set_pfields(uc._rt.leaf_nodes[2], amp=0.5)              # what it already read
    _scale(uc)
    assert _amps(uc)[2] == 0.5


@both_modes
def test_the_children_of_a_hand_written_note_keep_its_value(control):
    uc, _ = _drawn(control)
    uc.set_pfields(uc._rt.leaf_nodes[0], amp=0.99)
    _split_first(uc)
    assert _amps(uc) == [0.99, 0.99, 0.25, 0.5, 0.75]


@both_modes
def test_a_later_write_above_the_notes_wins(control):
    uc, _ = _drawn(control)
    uc.set_pfields(uc._rt.root, amp=0.3)
    _scale(uc)
    _split_first(uc)
    assert _amps(uc) == [0.3] * 5


def test_a_later_write_above_some_of_the_notes_wins_there():
    uc = _bar(((1, (1, 1)), (1, (1, 1))))
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root)
    first, _ = uc._rt.successors(uc._rt.root)
    uc.set_pfields(first, amp=0.3)
    uc._rt.insert_child(first, 1, proportion=2)                # a new note in that group
    assert _amps(uc) == [0.3, 0.3, 0.3, 0.5, 0.75]


@both_modes
def test_a_rule_written_since_is_still_a_rule(control):
    calls = []

    def draw():
        calls.append(1)
        return 0.7

    uc, _ = _drawn(control)
    uc.set_pfields(uc._rt.leaf_nodes[1], amp=Bind(draw))
    _scale(uc)
    assert _amps(uc)[1] == 0.7 and calls


def test_the_last_envelope_drawn_owns_the_notes_it_covers():
    uc, _ = _drawn(False)
    c, d = uc._rt.leaf_nodes[2:]
    uc.apply_envelope(Envelope([1, 0], times=[1]), 'amp', node=[c, d])
    assert _amps(uc) == [0, 0.25, 1, 0.5]
    uc.subdivide(uc._rt.leaf_nodes[0], (1, 1))
    assert _amps(uc) == [0, 0.125, 0.25, 1, 0.5]


def test_drawing_again_after_a_hand_edit_overwrites_it():
    uc, _ = _drawn(False)
    uc.set_pfields(uc._rt.leaf_nodes[2], amp=0.99)
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root)
    assert _amps(uc) == [0, 0.25, 0.5, 0.75]


# --- the handle -----------------------------------------------------------------

@both_modes
def test_a_handle_removes_the_envelope_and_nothing_else(control):
    uc, handle = _drawn(control, pfields={'amp': 0.1})
    assert isinstance(handle, int)
    uc.set_pfields(uc._rt.leaf_nodes[2], amp=0.99)
    uc.remove_envelope(handle)
    assert _amps(uc) == [0.1, 0.1, 0.99, 0.1]
    _scale(uc)
    assert _amps(uc) == [0.1, 0.1, 0.99, 0.1]
    with pytest.raises(KeyError):
        uc.remove_envelope(handle)


def test_one_handle_per_node_and_none_for_silence():
    uc = _bar((1, 1, -1, 1))
    a, b, r, d = uc._rt.leaf_nodes
    handles = uc.apply_envelope(LINE, 'amp', node=[a, b], scope='per_node')
    assert len(set(handles)) == 2
    with pytest.warns(RuntimeWarning, match='no sounding leaves'):
        assert uc.apply_envelope(LINE, 'amp', node=r) is None


def test_removing_an_envelope_that_was_drawn_over_changes_nothing():
    uc, first = _drawn(False)
    second = uc.apply_envelope(Envelope([1, 0], times=[1]), 'amp', node=uc._rt.root)
    uc.remove_envelope(first)
    assert _amps(uc) == [1, 0.75, 0.5, 0.25]
    uc.remove_envelope(second)
    assert _amps(uc) == [None] * 4


def test_a_baked_envelope_sends_no_control_signal():
    uc, _ = _drawn(False)
    assert uc.resolved_control_envelopes() == []
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=True)     # and does not block one
    assert len(uc.resolved_control_envelopes()) == 1


def test_a_baked_envelope_is_one_curve_across_instruments():
    uc = _bar()
    uc.set_instrument(uc._rt.leaf_nodes[2], 'kl_sine')
    assert isinstance(uc.apply_envelope(LINE, 'amp', node=uc._rt.root), int)
    uc.set_instrument(uc._rt.leaf_nodes[1], 'kl_saw')
    _scale(uc)
    assert _amps(uc) == pytest.approx([0, 1 / 2, 2 / 3, 5 / 6], abs=1e-6)


# --- copies and parts -------------------------------------------------------------

COPIES = {
    'copy': lambda uc: uc.copy(),
    'deepcopy': copy.deepcopy,
    'times one': lambda uc: uc * F(1),
    'twice as long': lambda uc: uc * F(2),
    'from_subtree': lambda uc: uc.from_subtree(uc._rt.root),
}


@both_modes
@pytest.mark.parametrize('dup', COPIES, ids=list(COPIES))
def test_a_copy_goes_on_following(dup, control):
    uc, _ = _drawn(control)
    uc.set_pfields(uc._rt.leaf_nodes[2], amp=0.99)
    twin = COPIES[dup](uc)
    assert _amps(twin) == [0, 0.25, 0.99, 0.75]
    _split_first(twin)
    assert _amps(twin) == [0, 0.125, 0.25, 0.99, 0.75]
    assert _amps(uc) == [0, 0.25, 0.99, 0.75]                          # and the source is left alone


@pytest.mark.parametrize('control', [False, pytest.param(True, marks=pytest.mark.xfail(
    strict=True, reason='AF35-47: a copied control envelope carries no timing signature'))],
    ids=['baked', 'control'])
def test_a_copy_follows_a_change_of_weight(control):
    uc, _ = _drawn(control)
    twin = uc.copy()
    _scale(twin)
    assert _amps(twin) == pytest.approx([0, 1 / 2, 2 / 3, 5 / 6], abs=1e-6)


# --- rests --------------------------------------------------------------------------

@both_modes
def test_silencing_a_note_inside_leaves_the_others(control):
    uc, _ = _drawn(control)
    uc.make_rest(uc._rt.leaf_nodes[1])
    assert [a for a, e in zip(_amps(uc), uc) if not e.is_rest] == [0, 0.5, 0.75]


def test_silencing_everything_under_it_says_nothing_and_waking_it_restores_it(recwarn):
    uc, _ = _drawn(False)
    uc.make_rest(uc._rt.root)
    assert not [w for w in recwarn if 'nvelope' in str(w.message)]
    uc.make_sounding(uc._rt.root)
    _scale(uc)
    assert _amps(uc) == pytest.approx([0, 1 / 2, 2 / 3, 5 / 6], abs=1e-6)
