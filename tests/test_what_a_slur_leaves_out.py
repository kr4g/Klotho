"""A composer who asks for a slur is told what they did not get, and why.

Docket: SPLIT-7 (effects), SPLIT-8 (a note left over), SPLIT-9 (a rest blamed on
the instrument).
"""

import warnings

import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.instruments import SynthDefFX


def _uc(prolatio, instruments=()):
    uc = UC(tempus='4/4', prolatio=prolatio, bpm=60, inst='kl_tri')
    for i, name in instruments:
        uc.set_instrument(uc._rt.leaf_nodes[i], name)
    return uc


def _slurs(uc):
    return [spec['leaf_nodes'] for spec in uc._slur_specs.values()]


both = pytest.mark.parametrize('mode', ['span', 'per_node'])


def _slur(uc, mode):
    return uc.apply_slur(node=[uc._rt.root] if mode == 'per_node' else uc._rt.root, mode=mode)


@both
@pytest.mark.parametrize('prolatio, instruments, alone', [
    ((1, 1, 1), [(2, 'kl_saw')], [2]),                 # tri tri | saw
    ((1, -1, 1, 1), [], [0]),                          # note, rest, two notes
    ((1, 1, 1, 1), [(0, 'kl_saw'), (3, 'kl_saw')], [0, 3]),
])
def test_a_note_left_outside_the_slur_is_named(mode, prolatio, instruments, alone):
    uc = _uc(prolatio, instruments)
    names = ', '.join(str(uc._rt.leaf_nodes[i]) for i in alone)
    with pytest.warns(RuntimeWarning, match=rf'node\(s\) {names} stay outside'):
        _slur(uc, mode)
    (arc,) = _slurs(uc)
    assert len(arc) == 2


@both
@pytest.mark.parametrize('instruments', [[], [(2, 'kl_saw')]])
def test_rests_that_leave_no_run_are_the_reason_whatever_the_instruments(mode, instruments):
    uc = _uc((1, -1, 1), instruments)
    with pytest.warns(RuntimeWarning, match='no two adjacent notes'):
        assert _slur(uc, mode) == []
    assert _slurs(uc) == []


@both
def test_an_instrument_change_that_leaves_no_run_is_refused(mode):
    uc = _uc((1, 1), [(1, 'kl_saw')])
    with pytest.raises(ValueError, match='instrument change'):
        _slur(uc, mode)


@both
def test_an_effect_under_a_slur_is_refused_and_nothing_is_drawn(mode):
    uc = _uc((1, 1, 1))
    uc.set_instrument(uc._rt.leaf_nodes[1], SynthDefFX('kl_reverb'))
    with pytest.raises(ValueError, match=f'node {uc._rt.leaf_nodes[1]}: it is bound to an effect'):
        _slur(uc, mode)
    assert _slurs(uc) == []


@both
def test_a_plain_slur_says_nothing(mode):
    uc = _uc((1, 1, 1))
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        _slur(uc, mode)
    assert _slurs(uc) == [tuple(uc._rt.leaf_nodes)]


def test_a_change_of_instrument_beside_a_rest_is_still_refused():
    # tri, saw, rest: the two notes touch, so the rest is not the reason.
    with pytest.raises(ValueError, match='instrument change'):
        _slur(_uc((1, 1, -1), [(1, 'kl_saw')]), 'span')


def test_one_note_each_is_named_as_the_reason():
    uc = _uc((1, 1))
    with pytest.warns(RuntimeWarning, match='is a single note') as said:
        uc.apply_slur(node=uc._rt.leaf_nodes, mode='per_node')
    assert len(said) == 2 and _slurs(uc) == []


@pytest.mark.parametrize('door', [lambda uc: uc.leaves.apply_slur(), lambda uc: uc.root.apply_slur(),
                                  lambda uc: uc.apply_slur(uc._rt.root)])
def test_the_warning_points_at_the_line_that_asked(door):
    with pytest.warns(RuntimeWarning, match='stay outside') as said:
        door(_uc((1, -1, 1, 1)))
    assert said[0].filename == __file__
