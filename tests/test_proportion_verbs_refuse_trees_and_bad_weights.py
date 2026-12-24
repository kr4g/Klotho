"""The verbs of ``rhythm_trees.algorithms`` that take a sequence of numbers.

A tree iterates as its node ids, so each of these verbs used to read the ids
0, 1, 2 ... as proportions. Weights that no rhythm tree can hold are refused,
and what the verbs return agrees with what the tree itself plays.
"""
from decimal import Decimal
from fractions import Fraction as F
import inspect

import numpy as np
import pytest

from klotho.chronos import Meas, RhythmTree
from klotho.chronos.rhythm_trees import algorithms as A


def _nested():
    return RhythmTree(meas='4/4', subdivisions=((2, (1, 1)), 1, 1))


# ---------------------------------------------------------------- a tree

SEQUENCE_VERBS = {
    'measure_ratios': (),
    'sum_proportions': (),
    'measure_complexity': (),
    'reduced_decomposition': (Meas('4/4'),),
    'strict_decomposition': (Meas('4/4'),),
    'ratios_to_subdivs': (),
    'auto_subdiv': (),
    'clean_subdivs': (),
    'rhythm_pair': (),
}


@pytest.mark.parametrize('name', SEQUENCE_VERBS)
def test_a_sequence_verb_refuses_a_tree_by_name(name):
    with pytest.raises(TypeError) as e:
        getattr(A, name)(_nested(), *SEQUENCE_VERBS[name])
    said = str(e.value)
    assert name in said and 'RhythmTree' in said and 'pass' in said


def test_the_refusal_reaches_a_keyword_argument():
    with pytest.raises(TypeError, match='RhythmTree'):
        A.measure_ratios(subdivs=_nested())
    assert A.measure_ratios(subdivs=(1, 1)) == (F(1, 2), F(1, 2))
    with pytest.raises(TypeError, match='subdivs'):
        A.measure_ratios()


def test_the_remedies_the_refusals_name_give_the_right_numbers():
    rt = _nested()
    quarters = (F(1, 4),) * 4
    assert A.measure_ratios(rt.subdivisions) == quarters
    assert A.ratios_to_subdivs(A.measure_ratios(rt.subdivisions)) == (1, 1, 1, 1)
    assert A.sum_proportions(rt.subdivisions) == 4


def test_no_public_verb_reads_a_tree_as_numbers():
    """The next verb added to the module is held to the same rule."""
    take_a_tree = {'decompose', 'flatten', 'diminish', 'augment',
                   'scale_tempus', 'filtrage', 'evide', 'segment', 'fuse'}
    public = {n for n, f in vars(A).items()
              if inspect.isfunction(f) and not n.startswith('_')
              and f.__module__ == A.__name__}
    assert take_a_tree <= public
    for name in public - take_a_tree:
        verb = getattr(A, name)
        needed = [p for p in inspect.signature(verb).parameters.values()
                  if p.default is p.empty]
        with pytest.raises(TypeError):
            verb(_nested(), *[Meas('4/4')] * (len(needed) - 1))


# ------------------------------------------------------- measure_ratios

@pytest.mark.parametrize('bad', [
    (0, 1), (1, 0), (True, 1), (1, False), (1.5, 1), (float('nan'), 1),
    (float('inf'), 1), ('1', 1), (None, 1), (Decimal(1), 1), (-1.0, 1),
    ((0, (1, 1)), 1), ((2.0, (1, 1)), 1), ((2, (1, 0)), 1), ((2,), 1),
    ((2, 3), 1), (np.float64(1.5), 1),
])
@pytest.mark.parametrize('verb', ['measure_ratios', 'sum_proportions',
                                  'measure_complexity'])
def test_a_weight_no_rhythm_tree_can_hold_is_refused(verb, bad):
    with pytest.raises(ValueError, match=r'at S'):
        getattr(A, verb)(bad)


def test_the_refusal_names_the_place():
    with pytest.raises(ValueError, match=r'S\[1\]\[1\]\[0\] cannot be zero'):
        A.measure_ratios((1, (2, (0, 1))))


@pytest.mark.parametrize('s, ratios', [
    ((1, 1, 1), (F(1, 3), F(1, 3), F(1, 3))),
    ((2, -1, 1), (F(1, 2), F(-1, 4), F(1, 4))),
    ((1.0, 1), (F(1, 2), F(1, 2))),                     # a tied leaf counts
    ((np.int32(1), np.int64(3)), (F(1, 4), F(3, 4))),
    (((2, (1, 1)), 1), (F(1, 3), F(1, 3), F(1, 3))),
    (([2, [1, 1]], 1), (F(1, 3), F(1, 3), F(1, 3))),    # lists nest too
    ((10**20, 10**20), (F(1, 2), F(1, 2))),
    # a rest inside a resting group rests
    (((-2, (1, -1)), 1), (F(-1, 3), F(-1, 3), F(1, 3))),
    (((-2, (-1, -1)), 1), (F(-1, 3), F(-1, 3), F(1, 3))),
    (((-2, ((-1, (1, -1)), 1)), 2),
     (F(-1, 8), F(-1, 8), F(-1, 4), F(1, 2))),
    # an empty group is one leaf
    (((2, ()), 1), (F(2, 3), F(1, 3))),
])
def test_measure_ratios_by_hand(s, ratios):
    out = A.measure_ratios(s)
    assert out == ratios
    assert all(type(r) is F for r in out)
    assert out == RhythmTree(meas='1/1', subdivisions=s).durations


def test_a_group_rested_in_place_measures_as_rest():
    rt = _nested()
    rt.make_rest(rt.successors(rt.root)[0])
    assert A.measure_ratios(rt.subdivisions) == (
        F(-1, 4), F(-1, 4), F(1, 4), F(1, 4))


def test_sum_proportions_counts_ties_rests_and_groups():
    total = A.sum_proportions((2, -1, 1.0, (-3, (1, 1))))
    assert total == 7 and type(total) is int


# ---------------------------------------------------- ratios_to_subdivs

def test_ratios_to_subdivs_keeps_the_sign_of_a_rest():
    assert A.ratios_to_subdivs((F(-1, 2), F(1, 3))) == (-3, 2)
    assert RhythmTree.from_ratios((F(-1, 2), F(1, 2))).durations == (
        F(-1, 2), F(1, 2))
    # a rest on its own used to come out as a note
    assert RhythmTree.from_ratios((F(-1, 2),)).durations == (F(-1, 2),)


@pytest.mark.parametrize('ratios, subdivs', [
    ((F(1, 2), F(1, 4), F(1, 4)), (2, 1, 1)),
    ((2, 4), (1, 2)),
    ((np.int64(2), 4), (1, 2)),
    ((F(-1, 3),), (-1,)),
    ((Meas('2/4'), Meas('1/4')), (2, 1)),
    ([F(1, 10**30), F(2, 10**30)], (1, 2)),
])
def test_ratios_to_subdivs_by_hand(ratios, subdivs):
    out = A.ratios_to_subdivs(ratios)
    assert out == subdivs and all(type(x) is int for x in out)


def test_ratios_to_subdivs_refuses_nothing_and_a_zero():
    with pytest.raises(ValueError, match='empty'):
        A.ratios_to_subdivs(())
    with pytest.raises(ValueError, match='empty'):
        RhythmTree.from_ratios(())
    with pytest.raises(ValueError, match=r'ratios\[1\] is zero'):
        A.ratios_to_subdivs((F(1, 2), 0, F(1, 3)))
    with pytest.raises(ValueError, match=r'ratios\[0\] is zero'):
        A.ratios_to_subdivs((F(0), F(0)))


@pytest.mark.parametrize('bad', [0.5, '1/2', True, None, Decimal('0.5'),
                                 float('nan'), np.float32(0.5)])
def test_ratios_to_subdivs_refuses_an_inexact_ratio(bad):
    with pytest.raises(TypeError, match=r'ratios\[1\]'):
        A.ratios_to_subdivs((F(1, 2), bad))


# --------------------------------------------------- measure_complexity

SIMPLE = (1, (1, 1))
TEN = (1, (4, 3, 3))      # ten parts in the time of one: not a power of two


@pytest.mark.parametrize('s, expected', [
    ((), False),
    ((1, 2, 5), False),
    ((SIMPLE, SIMPLE), False),
    ((TEN, SIMPLE), True),
    ((SIMPLE, TEN), True),
    ((SIMPLE, 1, SIMPLE, TEN), True),
    (((2, (SIMPLE, 1)), TEN), True),           # after a nested simple group
    (((2, (SIMPLE, TEN)), 1), True),           # a later sibling, one level in
    (((3, (1, 1, 1)), 1), False),              # three in the time of three
    (((-3, (1, 1, 1)), 1), False),             # the same group, resting
    ((SIMPLE, (1, (1, 1.0, 1))), True),        # ties count as length
    (((1, (1, 1.0)), 1), False),
    (((2, ()), 1), False),
])
def test_measure_complexity_looks_at_every_group(s, expected):
    assert A.measure_complexity(s) is expected


@pytest.mark.parametrize('wrap', [np.array, iter, list, lambda s: (x for x in s)])
def test_any_sequence_of_good_weights_will_do(wrap):
    # As in the RhythmTree constructor.
    from klotho.chronos.rhythm_trees.algorithms import measure_ratios, sum_proportions
    assert measure_ratios(wrap((1, 2, -1))) == (F(1, 4), F(1, 2), F(-1, 4))
    assert sum_proportions(wrap((1, 2, -1))) == 4
    assert measure_ratios(subdivs=wrap((1, 1))) == (F(1, 2),) * 2


def test_a_numpy_number_is_refused_by_name_and_not_by_python():
    with pytest.raises((TypeError, ValueError)) as said:
        A.measure_ratios(np.array(3))
    assert '0-d' not in str(said.value)
