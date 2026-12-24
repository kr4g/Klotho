"""A bar taken out whole keeps the time signature it was written in, and a
continuation cut out on its own keeps its tie.

Docket: AF2-4, RT-42 (6/8 came back as 3/4), RT-18 (``decompose(depth=)`` lost
the tie marker when the cut fell on the tied leaf). Signatures are worked by
hand: ``span`` bars of n/d are (n*span)/d.
"""

from fractions import Fraction

import pytest

from klotho.chronos import RhythmTree as RT, TemporalUnit as UT
from klotho.chronos.temporal_units.algorithms import decompose
from klotho.thetos import CompositionalUnit as UC

WRITTEN = ['6/8', '4/4', '2/4', '12/8', '3/4', '9/8']


@pytest.mark.parametrize('meas', WRITTEN)
def test_a_rhythm_tree_rebuilt_whole_keeps_its_signature(meas):
    rt = RT(meas=meas, subdivisions=(1, (2, (1, 1)), 1))
    for again in (RT.from_tree(rt), rt.subtree(rt.root)):
        assert str(again.meas) == meas
        assert again.durations == rt.durations


@pytest.mark.parametrize('cls', [UT, UC])
@pytest.mark.parametrize('tempus', WRITTEN)
def test_decomposing_at_depth_zero_keeps_the_signature(cls, tempus):
    unit = cls(tempus=tempus, prolatio=(1, 1, 1), beat='1/8', bpm=60)
    whole, = decompose(unit, depth=0).seq
    assert str(whole.tempus) == tempus
    assert whole.duration == pytest.approx(unit.duration)


def test_from_subtree_of_the_root_agrees_with_copy():
    uc = UC(tempus='6/8', prolatio=(1, 1, 1), beat='1/8', bpm=60)
    assert str(uc.from_subtree(uc._rt.root).tempus) == str(uc.copy().tempus) == '6/8'


@pytest.mark.parametrize('meas, span, written', [
    ('4/4', 2, '8/4'), ('6/8', 2, '12/8'), ('4/4', Fraction(1, 2), '2/4'),
    ('3/4', Fraction(1, 2), '3/8'),
])
def test_several_bars_become_one_bar_on_the_same_note_value(meas, span, written):
    rt = RT(meas=meas, span=span, subdivisions=(1, 1))
    for one_bar in (RT.from_tree(rt), rt.subtree(rt.root)):
        assert str(one_bar.meas) == written and one_bar.span == 1
        assert one_bar.durations == rt.durations


def test_an_inner_group_takes_its_duration_as_its_signature():
    rt = RT(meas='6/8', subdivisions=(1, (2, (1, 1))))
    group = [n for n in rt.nodes if list(rt.successors(n)) and n != rt.root][0]
    assert str(rt.subtree(group).meas) == '1/2'          # two thirds of 3/4


def test_a_tied_leaf_cut_out_alone_keeps_its_tie():
    cut = decompose(UT(tempus='4/4', prolatio=(1, 1.0, -1, 1), bpm=60), depth=1)
    assert [u._rt.subdivisions for u in cut.seq] == [(1,), (1.0,), (-1,), (1,)]
    assert [str(u.tempus) for u in cut.seq] == ['1/4'] * 4


def test_a_tie_into_a_deeper_group_keeps_its_marker_at_every_depth():
    ut = UT(tempus='6/8', prolatio=(1, (1, (1.0, 1)), 1), beat='1/8', bpm=60)
    assert [u._rt.subdivisions for u in decompose(ut, depth=1).seq] == [(1,), (1.0, 1), (1,)]
    assert [u._rt.subdivisions for u in decompose(ut, depth=2).seq] == [(1,), (1.0,), (1,), (1,)]
