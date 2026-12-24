"""A rest cut out of a tree is still a rest, whoever reads it, and a rhythm
that is not a tuple is refused with the spelling that works.

Docket: TEMPUS-2 / AUD-88 (the subtree of a rest had a negative time signature
and a sounding note under it), RETRO-22 (``subdivisions=3``).
"""

from fractions import Fraction as F

import numpy as np
import pytest

from klotho.chronos import RhythmTree as RT, TemporalUnit as UT
from klotho.chronos.temporal_units.algorithms import decompose
from klotho.thetos import CompositionalUnit as UC


def test_the_subtree_of_a_rest_leaf_is_a_bar_of_rest():
    rt = RT(meas='4/4', subdivisions=(1, -2, 1))
    part = rt.subtree(rt.leaf_nodes[1])
    assert str(part.meas) == '1/2'
    assert part.subdivisions == (-1,) and part.durations == (F(-1, 2),)


def test_the_subtree_of_a_rest_group_is_all_rests_under_a_positive_signature():
    rt = RT(meas='4/4', subdivisions=(1, (-2, (1, 1)), 1))
    group = [n for n in rt.nodes if n != rt.root and list(rt.successors(n))][0]
    part = rt.subtree(group)
    assert str(part.meas) == '1/2'
    assert part.durations == (F(-1, 4), F(-1, 4))


@pytest.mark.parametrize('subdivisions', [(1, -2, 1), (1, (-2, (1, 1)), 1)])
def test_every_reader_agrees_that_a_cut_out_rest_is_silent(subdivisions):
    rt = RT(meas='4/4', subdivisions=subdivisions)
    for node in rt.nodes:
        if rt[node]['proportion'] < 0:
            unit = UT.from_rt(rt.subtree(node))
            assert all(event.is_rest for event in unit)


@pytest.mark.parametrize('cls', [UT, UC])
def test_cutting_a_unit_apart_keeps_its_silence_in_place(cls):
    unit = cls(tempus='4/4', prolatio=(1, -2, 1), bpm=60)
    parts = decompose(unit, depth=1).seq
    assert [[e.is_rest for e in part] for part in parts] == [[False], [True], [False]]
    assert [part.duration for part in parts] == [1.0, 2.0, 1.0]


@pytest.mark.parametrize('cls', [
    lambda s: RT(meas='4/4', subdivisions=s), lambda s: UT(prolatio=s), lambda s: UC(prolatio=s),
], ids=['RT', 'UT', 'UC'])
@pytest.mark.parametrize('bare', [3, np.int64(3), 2.0, None, True])
def test_a_bare_number_is_refused_and_the_message_shows_a_tuple(cls, bare):
    with pytest.raises((TypeError, ValueError), match=r'\(1, 1, 1\)'):
        cls(bare)


def test_a_tree_as_the_whole_subdivision_is_refused_and_nested_is_fine():
    inner = RT(meas='2/4', subdivisions=(1, 1))
    with pytest.raises(TypeError, match='rt.subdivisions'):
        RT(meas='4/4', subdivisions=inner)
    assert RT(meas='4/4', subdivisions=(2, inner)).subdivisions == (2, (2, (1, 1)))


def test_any_sequence_of_proportions_still_builds():
    for s in ([1, 1, 2], (1, 1, 2), np.array([1, 1, 2]), iter((1, 1, 2)), range(1, 3)):
        assert RT(meas='4/4', subdivisions=s).durations[0] in (F(1, 4), F(1, 3))
