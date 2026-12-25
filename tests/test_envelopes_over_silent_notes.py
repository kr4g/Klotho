"""What an envelope does with a note that is silent when it is drawn, and what
its handle removes after its notes were cut apart or deleted.

Every unit is one 4/4 bar at 60, and the line runs from 0 to 1 over what it is
drawn on, so a note's value is its onset within that, over its length.
"""
from fractions import Fraction

import pytest

from klotho.dynatos import Envelope
from klotho.thetos import CompositionalUnit as UC

LINE = Envelope([0, 1], times=[1])
pytestmark = pytest.mark.filterwarnings('ignore::RuntimeWarning')


def _uc(prolatio=(1, 1, 1, 1), amp=None):
    return UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60, inst='kl_sqr',
              pfields=None if amp is None else {'amp': amp})


def _leaves(uc):
    return list(uc._rt.leaf_nodes)


def _amps(uc):
    return [uc.get_pfield(n, 'amp') for n in _leaves(uc)]


def _heard(uc):
    """What the control signal moves, note by note: (onset, reached or not)."""
    reached = {n for e in uc.resolved_control_envelopes() for n in e['target_nodes']}
    return [n in reached for n in _leaves(uc)]


both = pytest.mark.parametrize('control', [True, False], ids=['control', 'baked'])


@both
def test_a_group_silent_since_before_wakes_on_the_curve(control):
    uc = _uc(((2, (1, 1)), 1, 1))
    group = uc._rt.successors(uc._rt.root)[0]
    uc.set_pfields(group, amp=.4)
    uc.make_rest(group)
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=control)
    uc.make_sounding(group)
    # Baked, the line begins with the first note that sounded (ruling R91),
    # and what wakes before it takes its first value.
    assert _amps(uc) == ([0, .25, .5, .75] if control else [0, 0, 0, .5])


@both
def test_a_note_added_to_a_silent_group_wakes_on_the_curve(control):
    uc = _uc(((2, (1, 1)), 1, 1))
    group = uc._rt.successors(uc._rt.root)[0]
    uc.set_pfields(group, amp=.4)
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=control)
    uc.make_rest(group)
    uc._rt.add_child(group, proportion=1)
    uc.make_sounding(group)
    assert _amps(uc) == pytest.approx([0, 1 / 6, 1 / 3, .5, .75], abs=1e-6)


@both
def test_a_rest_divided_while_silent_wakes_on_the_curve(control):
    uc = _uc((1, -1, 1, 1), amp=.3)
    rest = _leaves(uc)[1]
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=control)
    uc.subdivide(rest, (1, 1))
    uc.make_sounding(rest)
    assert _amps(uc) == [0, .25, .375, .5, .75]
    assert _heard(uc) == [control] * 5


@both
def test_an_older_value_on_a_rest_gives_way_as_on_a_note(control):
    uc = _uc((1, -1, 1, 1))
    uc.leaves.set_pfields(amp=.5, include_rests=True)
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=control)
    uc.make_sounding(_leaves(uc)[1])
    assert _amps(uc) == [0, .25, .5, .75]


@both
def test_a_value_written_on_a_rest_since_stays(control):
    uc = _uc((1, -1, 1, 1), amp=.3)
    rest = _leaves(uc)[1]
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=control)
    uc.set_pfields(rest, amp=.9)
    uc.subdivide(rest, (1, 1))
    uc.make_sounding(rest)
    assert _amps(uc) == [0, .9, .9, .5, .75]


def test_a_rest_between_two_instruments_keeps_its_value():
    """Cut at once, the envelope lets go of its rests."""
    uc = _uc((1, -1, 1, 1))
    uc.set_pfields(_leaves(uc)[1], amp=.9)
    uc.set_instrument(_leaves(uc)[2:], 'kl_saw')
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=True)
    uc.make_sounding(_leaves(uc)[1])
    assert _amps(uc) == [0, .9, .5, .75]


# --- handles -------------------------------------------------------------

def _cut():
    uc = _uc(amp=.1)
    handle = uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=True)
    uc.set_instrument(_leaves(uc)[1], 'kl_saw')
    return uc, handle


@pytest.mark.parametrize('how', [
    lambda uc: uc, lambda uc: uc.copy(), lambda uc: uc * Fraction(2)], ids=['itself', 'copy', 'scaled'])
def test_the_handle_removes_an_envelope_cut_up_since(how):
    uc, handle = _cut()
    uc = how(uc)
    assert len(uc._control_envelopes) == 3
    uc.remove_envelope(handle)
    assert _amps(uc) == [.1] * 4 and uc.resolved_control_envelopes() == []
    with pytest.raises(KeyError):
        uc.remove_envelope(handle)


def test_the_handle_works_when_the_first_part_is_gone():
    uc, handle = _cut()
    uc.remove_subtree(_leaves(uc)[0])
    uc.remove_envelope(handle)
    assert _amps(uc) == [.1] * 3


def test_a_part_cut_off_is_as_old_as_its_envelope():
    """A new note under two envelopes belongs to the one drawn last."""
    uc = _uc((1, 1, (2, (1, 1))))
    group = uc._rt.successors(uc._rt.root)[2]
    uc.apply_envelope(LINE, 'amp', node=uc._rt.root, control=True)
    uc.apply_envelope(Envelope([.8, .9], times=[1]), 'amp', node=group)
    uc.set_instrument(group, 'kl_saw')
    uc._rt.insert_child(group, 1, proportion=1)
    assert _amps(uc) == pytest.approx([0, .25, .8, .8 + .1 / 3, .8 + .2 / 3], abs=1e-6)


@both
def test_a_list_passes_over_a_part_whose_notes_were_deleted(control):
    uc = _uc(amp=.1)
    first, second = _leaves(uc)[:2]
    handles = uc.apply_envelope(LINE, 'amp', node=[first, second], scope='per_node',
                                control=control)
    uc.remove_subtree(first)
    uc.remove_envelope(handles)
    assert _amps(uc) == [.1] * 3
    with pytest.raises(KeyError):
        uc.remove_envelope(handles)


def test_a_number_never_given_out_removes_nothing():
    uc = _uc(amp=.1)
    handle = uc.apply_envelope(LINE, 'amp', node=uc._rt.root)
    with pytest.raises(KeyError):
        uc.remove_envelope([handle, 99])
    assert _amps(uc) == [0, .25, .5, .75]


def test_a_baked_envelope_that_lost_its_notes_can_still_be_removed():
    uc = _uc(amp=.1)
    first = _leaves(uc)[0]
    handle = uc.apply_envelope(LINE, 'amp', node=first)
    uc.remove_subtree(first)
    uc.remove_envelope(handle)
    assert _amps(uc) == [.1] * 3
