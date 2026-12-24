"""Two rules of the rhythm operators: one ratio per event, and one spelling
per sound out of ``flatten``."""
from fractions import Fraction as F
from itertools import product

import pytest

from klotho.chronos import RhythmTree, TemporalUnit
from klotho.chronos.rhythm_trees.algorithms import (
    augment, diminish, flatten, scale_tempus)
from klotho.chronos.temporal_units.algorithms import flatten as ut_flatten
from klotho.thetos import CompositionalUnit


def _bar():
    return RhythmTree(meas='4/4', subdivisions=(1, 1, 1, 1))


# ------------------------------------------------- one event named twice

@pytest.mark.parametrize('index', [[2, 2], [2, -2], (2, 0, 2)])
def test_scale_refuses_two_ratios_on_one_event(index):
    rt = _bar()
    with pytest.raises(ValueError, match='event 2 twice'):
        rt.scale(index, [3] * len(index))
    assert rt.durations == (F(1, 4),) * 4      # refused before any change


def test_scale_refuses_it_on_a_unit_too():
    uc = CompositionalUnit(tempus='4/4', prolatio=(1, 1, 1, 1))
    with pytest.raises(ValueError, match='event 2 twice'):
        uc._rt.scale([2, 2], [3, 3])
    assert uc._rt.durations == (F(1, 4),) * 4


def test_the_remedies_scale_names_agree():
    # 1 : 1 : 9 : 1 of a 4/4 bar
    expected = (F(1, 12), F(1, 12), F(3, 4), F(1, 12))
    assert _bar().scale(2, 9).durations == expected
    assert _bar().scale(2, 3).scale(2, 3).durations == expected
    # and different events in one call are still one call
    assert _bar().scale([0, 2], [2, 3]).durations == (
        F(2, 7), F(1, 7), F(3, 7), F(1, 7))


def test_the_other_verbs_keep_their_one_answer():
    with pytest.raises(ValueError, match='same position twice'):
        scale_tempus(_bar(), (3, 3), (2, 2))
    # taking an event out twice takes it out once
    assert diminish(_bar(), (2, 2)).durations == (F(1, 4),) * 3
    assert _bar().extract([2, 2]).durations == (F(1, 3),) * 3
    # two additions at one position go in the order given
    assert augment(_bar(), (F(1, 8), F(1, 2)), (1, 1)).durations == (
        F(1, 4), F(1, 8), F(1, 2), F(1, 4), F(1, 4), F(1, 4))


# --------------------------------------------------------- flatten

def _spelling(rt):
    return str(rt.meas), rt.subdivisions


@pytest.mark.parametrize('meas, s, flat', [
    ('4/4', (1, 1, 1, 1), ('4/4', (1, 1, 1, 1))),
    ('3/4', (2, 1, 1, 1), ('15/20', (6, 3, 3, 3))),
    ('6/8', (3, 3), ('6/8', (3, 3))),
    ('4/4', (2, 2), ('2/2', (1, 1))),
    ('6/8', (2, 2, 2), ('3/4', (1, 1, 1))),
    ('4/4', (1, 1.0, 1, 1), ('4/4', (2, 1, 1))),
    ('4/4', (1, 1.0, 1, 1.0), ('2/2', (1, 1))),
    ('4/4', (1, 1.0, -2), ('2/2', (1, -1))),
    ('4/4', (1, 1.0, 1.0, 1.0), ('1/1', (1,))),
])
def test_flatten_by_hand(meas, s, flat):
    rt = RhythmTree(meas=meas, subdivisions=s)
    assert _spelling(flatten(rt)) == flat
    assert _spelling(flatten(flatten(rt))) == flat


def test_flatten_folds_the_span_in():
    out = flatten(RhythmTree(span=2, meas='3/4', subdivisions=(1, 1)))
    assert (out.span, *_spelling(out)) == (1, '6/4', (3, 3))


def test_equal_sound_has_one_flattening():
    """Every tied and untied writing of four beats, against its durations."""
    seen = {}
    for leaves in product((1, 1.0, 2, 2.0, -1), repeat=3):
        rt = RhythmTree(meas=f'{int(sum(map(abs, leaves)))}/4',
                        subdivisions=leaves)
        events = []
        for i, x in enumerate(leaves):
            if isinstance(x, float) and i and events[-1] > 0:
                events[-1] += F(int(x), 4)
            else:
                events.append(F(int(x), 4))
        once = flatten(rt)
        assert once.durations == tuple(events)
        assert _spelling(flatten(once)) == _spelling(once)
        assert seen.setdefault(tuple(events), _spelling(once)) == _spelling(once)
    assert len(seen) < 125          # some rhythms were written more than once


def test_a_unit_flattens_the_same_way():
    ut = TemporalUnit(tempus='4/4', prolatio=(1, 1.0, 1, 1.0), bpm=60)
    out = ut_flatten(ut)
    assert str(out.tempus) == '2/2' and out.prolationis == (1, 1)
    assert tuple(out.durations) == (2.0, 2.0)
