"""An envelope written into the notes is still a curve over the passage: when an
edit moves the notes, the curve is read again where they now are, and whatever
the composer wrote by hand since then stays.

Docket: AF2-2, AF35-2, ENV-21, AF35-5, ENV-14 (criterion F28, rulings R88 and
R89). The passage throughout is a 4/4 bar at 60, four seconds, under a straight
line from 0 to 1, so a note's value is its onset divided by four.
"""

import copy
import pickle
import warnings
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


@both_modes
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


@pytest.mark.parametrize('which', [0, 5])
def test_silencing_the_first_or_last_note_does_not_bend_the_curve(which):
    """Ruling R91: the range is fixed when the envelope is drawn."""
    uc, _ = _drawn(False, (1,) * 6)
    before = _amps(uc)
    uc.make_rest(uc._rt.leaf_nodes[which])
    kept = [i for i in range(6) if i != which]
    assert [_amps(uc)[i] for i in kept] == [before[i] for i in kept]
    uc.make_sounding(uc._rt.leaf_nodes[which])
    assert _amps(uc) == before


def test_silencing_does_not_bend_it_at_the_next_edit_either():
    uc, _ = _drawn(False)
    uc.make_rest(uc._rt.leaf_nodes[0])
    uc.subdivide(uc._rt.leaf_nodes[3], (1, 1))
    assert _amps(uc)[1:] == [0.25, 0.5, 0.75, 0.875]


def test_clearing_one_note_leaves_the_curve_on_the_others():
    uc, _ = _drawn(False, pfields={'amp': 0.1})
    uc.clear_parameters(uc._rt.leaf_nodes[0])
    assert _amps(uc) == [0.1, 0.25, 0.5, 0.75]
    uc._rt.insert_child(uc._rt.root, 2, proportion=1)          # a new note elsewhere is under it
    assert _amps(uc) == pytest.approx([0.1, 0.2, 0.4, 0.6, 0.8], abs=1e-6)


@pytest.mark.parametrize('prune', [lambda uc, n: uc.prune(n), lambda uc, n: uc._rt.prune(n)],
                         ids=['unit', 'tree'])
def test_a_silenced_envelope_survives_an_edit_elsewhere(prune):
    uc = _bar(((2, (1, 1)), 1, 1))
    group = uc._rt.successors(uc._rt.root)[0]
    uc.apply_envelope(LINE, 'amp', node=group)
    uc.make_rest(group)
    prune(uc, uc._rt.leaf_nodes[3])
    uc.make_sounding(group)
    assert _amps(uc) == [0, 0.5, None]
    uc._rt.set_node_data(uc._rt.leaf_nodes[0], proportion=3)
    assert _amps(uc) == [0, 0.75, None]


def test_a_note_that_was_silent_when_it_was_drawn_joins_when_it_sounds():
    uc, _ = _drawn(False, (1, 1, -1, 1))
    assert _amps(uc)[2] is None
    uc.make_sounding(uc._rt.leaf_nodes[2])
    assert _amps(uc) == [0, 0.25, 0.5, 0.75]


# --- who wrote it last, through a row of edits --------------------------------------------

def _split_and_add(uc, note, S=(1, 1)):
    uc.subdivide(note, S)
    uc._rt.insert_child(note, 1, proportion=1)


@both_modes
def test_a_value_on_a_group_holds_for_notes_added_there_later(control):
    uc, _ = _drawn(control, ((2, (1, 1)), 1, 1))
    group = uc._rt.successors(uc._rt.root)[0]
    uc.set_pfields(group, amp=0.3)
    _split_and_add(uc, uc._rt.leaf_nodes[0])
    uc._rt.insert_child(group, 1, proportion=1)
    assert _amps(uc) == [0.3] * 5 + [0.5, 0.75]


@both_modes
def test_a_value_on_a_group_outlives_the_notes_it_had(control):
    uc, _ = _drawn(control, ((2, (1, 1)), 1, 1))
    group = uc._rt.successors(uc._rt.root)[0]
    old = uc._rt.leaf_nodes[:2]
    uc.set_pfields(group, amp=0.3)
    uc._rt.add_child(group, proportion=1)
    for n in old:
        uc.prune(n)
    assert _amps(uc) == [0.3, 0.5, 0.75]


@pytest.mark.parametrize('S', [(1, 1), (1, -1, 1)], ids=['notes', 'with a rest'])
@pytest.mark.parametrize('kw', [{}, {'pfields': {'amp': 0.1}}], ids=['no default', 'default'])
@both_modes
def test_a_new_note_takes_the_curve_whatever_happened_before(control, kw, S):
    uc, _ = _drawn(control, **kw)
    uc._rt.subdivide(uc._rt.leaf_nodes[0], S)
    uc._rt.insert_child(uc._rt.root, 2, proportion=1)          # third of five beats
    assert _amps(uc)[-3:] == pytest.approx([0.4, 0.6, 0.8], abs=1e-6)


@both_modes
def test_a_group_moved_in_keeps_its_own_value(control):
    uc = _bar((1, 1, 1, (1, (1, 1))), pfields={'amp': 0.1})
    a, b, c, d = uc._rt.successors(uc._rt.root)
    uc.set_pfields(d, amp=0.7)
    uc.apply_envelope(LINE, 'amp', node=a, control=control)
    uc._rt.move_subtree(d, a)
    assert _amps(uc) == [0.7, 0.7, 0.1, 0.1]


@both_modes
def test_a_covered_note_moved_into_another_goes_on_following(control):
    uc, _ = _drawn(control)
    a, b, c, d = uc._rt.leaf_nodes
    uc._rt.move_subtree(c, b)
    uc._rt.set_node_data(a, proportion=5)
    assert _amps(uc) == pytest.approx([0, 5 / 7, 6 / 7], abs=1e-6)


def test_a_figure_that_brings_an_envelope_of_its_own_brings_only_numbers():
    donor, _ = _drawn(False, (1, 1), Envelope([5, 7], times=[1]))
    uc, handle = _drawn(False, pfields={'amp': 0.1})
    uc.graft_subtree(uc._rt.leaf_nodes[1], donor._rt)
    assert _amps(uc)[:3] == [0, 5, 6]
    uc.remove_envelope(handle)
    assert _amps(uc) == [0.1, 5, 6, 0.1, 0.1]


@both_modes
def test_passing_on_the_value_a_note_has_makes_it_the_callers(control):
    uc, _ = _drawn(control)
    n = uc._rt.leaf_nodes[2]
    uc.set_pfields(n, amp=uc.get_pfield(n, 'amp'))
    _scale(uc)
    assert _amps(uc) == pytest.approx([0, 1 / 2, 0.5, 5 / 6], abs=1e-6)


@pytest.mark.parametrize('edit', EDITS, ids=list(EDITS))
@both_modes
def test_removing_it_after_an_edit_leaves_nothing_behind(edit, control):
    uc, handle = _drawn(control, pfields={'amp': 0.1})
    EDITS[edit][0](uc)
    uc.remove_envelope(handle)
    assert set(_amps(uc)) == {0.1}
    assert all(uc._rt[n].get('amp') is None for n in uc._rt.nodes if n != uc._rt.root)


@both_modes
def test_removing_one_does_not_wake_the_one_under_it(control):
    uc, _ = _drawn(False, pfields={'amp': 0.1})
    uc.make_rest(uc._rt.leaf_nodes[3])
    second = uc.apply_envelope(LINE, 'amp', node=uc._rt.leaf_nodes[:3], control=control)
    uc.remove_envelope(second)
    _scale(uc)
    assert _amps(uc)[:3] == [0.1] * 3


def test_drawing_again_and_again_keeps_one_envelope():
    uc = _bar()
    handles = [uc.apply_envelope(LINE, 'amp', node=uc._rt.root) for _ in range(5)]
    assert len(uc._baked_envelopes) == 1
    for h in handles[:4]:
        uc.remove_envelope(h)
        assert _amps(uc) == [0, 0.25, 0.5, 0.75]


def test_an_edit_does_not_warn_in_the_name_of_apply_envelope():
    uc = _bar()
    uc.apply_envelope(LINE, 'amp', node=uc._rt.leaf_nodes[:2], endpoint=False)
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        uc.prune(uc._rt.leaf_nodes[1])


# --- saved, copied and taken apart --------------------------------------------------------

@both_modes
def test_a_saved_unit_goes_on_following(control):
    uc, handle = _drawn(control)
    uc.set_pfields(uc._rt.leaf_nodes[2], amp=0.99)
    back = pickle.loads(pickle.dumps(uc))
    _split_first(back)
    assert _amps(back) == [0, 0.125, 0.25, 0.99, 0.75]
    back.remove_envelope(handle)
    assert _amps(back) == [None, None, None, 0.99, None]


def test_a_unit_saved_by_an_older_version_loads_and_follows():
    uc, handle = _drawn(True)
    state = dict(uc.__dict__)
    for name in ('_baked_envelopes', '_envelope_records', '_overdrawn_envelopes'):
        del state[name]
    for n in uc._rt.leaf_nodes:
        uc._rt._rx[n]['amp'] = float(uc._rt._rx[n]['amp'])
    old = UC.__new__(UC)
    old.__setstate__(state)
    _split_first(old)
    assert _amps(old) == [0, 0.125, 0.25, 0.5, 0.75]
    old.apply_envelope(LINE, 'amp', node=old._rt.root)


REBUILDS = {'times one': COPIES['times one'], 'twice as long': COPIES['twice as long'],
            'from_subtree': COPIES['from_subtree'], 'rebuilt': lambda uc: uc._copy_rebuild()}


@pytest.mark.parametrize('dup', REBUILDS, ids=list(REBUILDS))
@both_modes
def test_a_copy_that_numbers_its_notes_anew_goes_on_following(dup, control):
    """AUD-46: after edits the copy's node ids are not the source's."""
    uc, _ = _drawn(control)
    uc._rt.insert_child(uc._rt.root, 0, proportion=1)
    uc.prune(uc._rt.leaf_nodes[1])
    uc.set_pfields(uc._rt.leaf_nodes[2], amp=0.99)
    twin = REBUILDS[dup](uc)
    _scale(twin)
    assert _amps(twin) == pytest.approx([0, 1 / 2, 0.99, 5 / 6], abs=1e-6)


@both_modes
def test_a_part_follows_its_own_envelope(control):
    uc = _bar(((2, (1, 1)), (2, (1, 1))))
    group = uc._rt.successors(uc._rt.root)[1]
    uc.apply_envelope(LINE, 'amp', node=group, control=control)
    part = uc.from_subtree(group)
    part._rt.scale(0, 3)
    assert _amps(part) == [0, 0.75]


@both_modes
def test_a_part_given_a_new_rhythm_keeps_a_later_hand_value(control):
    from klotho.chronos.temporal_units.algorithms import decompose
    uc, _ = _drawn(control, (1,), Envelope([0.2, 0.8], times=[1]))
    uc.set_pfields(uc._rt.leaf_nodes[0], amp=0.9)
    part = list(decompose(uc, prolatio=(1, 1, 1, 1)))[0]
    _scale(part)
    assert _amps(part) == [0.9] * 4


def test_a_value_read_off_an_envelope_and_kept_as_a_meta_field_is_only_a_number():
    uc, handle = _drawn(False, pfields={'amp': 0.1})
    n = uc._rt.leaf_nodes[2]
    uc.set_mfields(n, level=uc.get_pfield(n, 'amp'))
    uc.subdivide(n, (1, 1))
    uc.remove_envelope(handle)
    assert [e.mfields['level'] for e in list(uc)[2:4]] == [0.5, 0.5]
    assert set(_amps(uc)) == {0.1}


@both_modes
def test_taking_a_default_away_leaves_the_envelope_alone(control):
    uc, _ = _drawn(control, pfields={'amp': 0.1})
    uc._rt.remove_pfields(uc._rt.root, ['amp'])
    uc._rt.insert_child(uc._rt.root, 0, proportion=1)
    assert _amps(uc) == pytest.approx([0, 1 / 5, 2 / 5, 3 / 5, 4 / 5], abs=1e-6)


@both_modes
def test_a_part_taken_from_under_a_later_write_keeps_it(control):
    uc = _bar(((4, ((1, (1, 1)), 1)), 1))
    outer = uc._rt.successors(uc._rt.root)[0]
    inner = uc._rt.successors(outer)[0]
    uc.apply_envelope(LINE, 'amp', node=inner, control=control)
    uc.set_pfields(outer, amp=0.3)
    part = uc.from_subtree(inner)
    part._rt.insert_child(part._rt.root, 1, proportion=1)
    assert _amps(part) == [0.3] * 3


# --- the moving signal agrees with the table ---------------------------------------------------

def _signal(uc):
    return [(e['pfields'], e['target_nodes'], e['time_span']) for e in uc.resolved_control_envelopes()]


@pytest.mark.parametrize('write', [
    lambda uc, n: uc.set_pfields(n, amp=0.9),
    lambda uc, n: uc._rt.set_pfields(n, amp=0.9),
    lambda uc, n: uc.set_pfields(n, amp=Bind(lambda: 0.9)),
    lambda uc, n: uc.apply_envelope(Envelope([0.9, 0.9], times=[1]), 'amp', node=n),
], ids=['unit', 'tree', 'rule', 'plain envelope'])
def test_a_note_written_over_a_control_envelope_plays_what_was_written(write):
    """CAND-5, ENV-8: the table said .9 and the sound followed the curve."""
    uc, _ = _drawn(True)
    a, b, c, d = uc._rt.leaf_nodes
    assert _signal(uc) == [(['amp'], [a, b, c, d], (0, 4))]
    write(uc, c)
    assert _amps(uc) == [0, 0.25, 0.9, 0.75]
    assert _signal(uc) == [(['amp'], [a, b, d], (0, 4))]


def test_a_later_write_above_everything_ends_the_signal():
    uc, _ = _drawn(True)
    uc.set_pfields(uc._rt.root, amp=0.9)
    assert _signal(uc) == []


def test_one_of_two_fields_written_over_leaves_the_other():
    uc = _bar()
    uc.apply_envelope(LINE, ['amp', 'pan'], node=uc._rt.root, control=True)
    a, b, c, d = uc._rt.leaf_nodes
    uc.set_pfields(b, pan=0)
    assert _signal(uc) == [(['amp'], [a, b, c, d], (0, 4)), (['pan'], [a, c, d], (0, 4))]


def test_what_is_sent_to_the_synth_leaves_the_written_note_out():
    from klotho.utils.playback.supersonic.converters import convert_to_sc_payload
    uc, _ = _drawn(True)
    uc.set_pfields(uc._rt.leaf_nodes[2], amp=0.9)
    (sent,) = convert_to_sc_payload(uc)['control_data']['descriptors']
    assert [t['startTime'] for t in sent['targets']] == [0, 1, 3]


def test_cutting_one_envelope_at_an_instrument_leaves_the_others_theirs():
    uc = _bar(pfields={'pan': 0.1})
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=True)
    pan = uc.apply_envelope(LINE, 'pan', node=uc._rt.root)
    uc.set_instrument(uc._rt.leaf_nodes[2], 'kl_sine')          # cuts the control envelope
    _scale(uc)
    assert [e.pfields['pan'] for e in uc] == pytest.approx([0, 1 / 2, 2 / 3, 5 / 6])
    uc.remove_envelope(pan)
    assert [e.pfields['pan'] for e in uc] == [0.1] * 4


def test_the_fields_of_one_envelope_stay_in_the_order_given():
    uc = _bar()
    names = ['pan', 'amp', 'cutoff', 'freq', 'width']
    uc.apply_envelope(LINE, names, node=uc._rt.root)
    _scale(uc)
    assert all([k for k in uc._rt._rx[n] if k in names] == names for n in uc._rt.leaf_nodes)


def test_a_warning_from_an_edit_points_at_the_edit():
    for edit in (lambda uc, n: uc._rt.remove_subtree(n), lambda uc, n: uc.remove_subtree(n)):
        uc = _bar(((2, (1, 1)), 1, 1))
        group = uc._rt.successors(uc._rt.root)[0]
        uc.apply_envelope(LINE, 'amp', node=group, control=True)
        with pytest.warns(RuntimeWarning, match='Control envelope removed') as said:
            edit(uc, group)
        assert said[0].filename == __file__


@pytest.mark.parametrize('leave', [
    lambda uc, g: uc.prune(g), lambda uc, g: uc._rt.move_subtree(uc._rt.leaf_nodes[0], uc._rt.root)],
    ids=['the group is dissolved', 'the note is moved out'])
@both_modes
def test_a_note_that_leaves_the_group_written_over_is_back_under_the_curve(control, leave):
    uc, _ = _drawn(control, ((2, (1, 1)), 1, 1), pfields={'amp': 0.1})
    group = uc._rt.successors(uc._rt.root)[0]
    uc.set_pfields(group, amp=0.3)
    leave(uc, group)
    starts = [e.start / 4 for e in uc]
    left = 0.3 if len(uc._rt.successors(uc._rt.root)) == 4 and uc._rt.depth > 1 else None
    want = [0.3 if left and n in uc._rt.subtree_leaves(group) else s
            for n, s in zip(uc._rt.leaf_nodes, starts)]
    assert _amps(uc) == pytest.approx(want, abs=1e-6)


def test_notes_that_were_cleared_stay_clear_when_their_group_goes():
    uc, _ = _drawn(False, ((2, (1, 1)), 1, 1), pfields={'amp': 0.1})
    group = uc._rt.successors(uc._rt.root)[0]
    uc.clear_parameters(group)
    uc.prune(group)
    assert _amps(uc)[:2] == [0.1, 0.1]


def test_a_scaled_copy_knows_the_handles_of_envelopes_drawn_over():
    uc, first = _drawn(False)
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root)
    (uc * F(2)).remove_envelope(first)


def test_removing_the_envelope_of_a_part_leaves_nothing_on_it():
    from klotho.chronos.temporal_units.algorithms import decompose
    uc, _ = _drawn(True, (1,), Envelope([0.2, 0.8], times=[1]), pfields={'amp': 0.1})
    part = list(decompose(uc, prolatio=(1, 1, 1, 1)))[0]
    assert _amps(part) == [0.2] * 4
    (handle,) = part._control_envelopes
    part.remove_envelope(handle)
    assert _amps(part) == [0.1] * 4


@both_modes
def test_a_cleared_note_stays_cleared_when_the_notes_are_numbered_anew(control):
    uc, _ = _drawn(control, pfields={'amp': 0.1})
    uc._rt.remove_pfields(uc._rt.leaf_nodes[2], ['amp'])
    uc._rt.insert_child(uc._rt.root, 0, proportion=1)
    _scale(uc)
    assert [a == 0.1 for a in _amps(uc)] == [False, False, False, True, False]


def test_a_first_note_silent_when_it_was_drawn_stays_outside_the_range():
    uc, _ = _drawn(False, (-1, 1, 1, 1))
    assert _amps(uc)[1:] == pytest.approx([0, 1 / 3, 2 / 3], abs=1e-6)
    uc.make_sounding(uc._rt.leaf_nodes[0])
    uc.subdivide(uc._rt.leaf_nodes[3], (1, 1))
    assert _amps(uc) == pytest.approx([0, 0, 1 / 3, 2 / 3, 5 / 6], abs=1e-6)


def test_a_new_note_under_two_envelopes_belongs_to_the_later():
    uc = _bar()
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root)
    uc.apply_envelope(Envelope([5, 5], times=[1]), 'amp', node=uc._rt.leaf_nodes[:3])
    uc._rt.subdivide(uc._rt.leaf_nodes[1], (1, 1))
    uc._rt.insert_child(uc._rt.parent(uc._rt.leaf_nodes[1]), 1, proportion=1)
    assert _amps(uc) == [5, 5, 5, 5, 5, 0.75]


def test_a_rest_that_is_drawn_over_takes_the_new_curve_when_it_sounds():
    uc, _ = _drawn(False)
    uc.make_rest(uc._rt.leaf_nodes[1])
    uc.apply_envelope(Envelope([5, 5], times=[1]), 'amp', node=uc._rt.root)
    uc.make_sounding(uc._rt.leaf_nodes[1])
    assert _amps(uc) == [5] * 4


@both_modes
def test_a_group_value_handed_to_its_notes_still_counts_when_they_are_split(control):
    """`scale` dissolves the groups and gives each note what it inherited."""
    uc, _ = _drawn(control, ((2, (1, 1)), 1, 1))
    uc.set_pfields(uc._rt.successors(uc._rt.root)[0], amp=0.3)
    uc._rt.scale(3, 2)
    uc._rt.subdivide(uc._rt.leaf_nodes[0], (1, 1))
    assert _amps(uc)[:3] == [0.3] * 3
