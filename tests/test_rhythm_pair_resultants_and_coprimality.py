"""RhythmPair: the published resultants, and what is not a rhythm pair.

Expected values are the resultants printed in K. Haddad, *L'Unite
Temporelle* (2020), section 2.6, or a count of the pulses on an integer grid.
"""
from decimal import Decimal
from fractions import Fraction as F
from math import gcd

import numpy as np
import pytest

from klotho.chronos import RhythmPair, RhythmTree
from klotho.chronos.rhythm_trees.algorithms import rhythm_pair


def by_counting(a, b):
    """Walk one cycle of a * b units and measure between attacks."""
    attacks = [t for t in range(a * b + 1) if t % a == 0 or t % b == 0]
    return tuple(y - x for x, y in zip(attacks, attacks[1:]))


@pytest.mark.parametrize('pair, resultant', [
    ((7, 5), (5, 2, 3, 4, 1, 5, 1, 4, 3, 2, 5)),
    ((9, 5), (5, 4, 1, 5, 3, 2, 5, 2, 3, 5, 1, 4, 5)),
    ((3, 4), (3, 1, 2, 2, 1, 3)),
])
def test_published_and_documented_resultants(pair, resultant):
    assert RhythmPair(pair).beats == resultant
    assert rhythm_pair(pair, MM=True) == rhythm_pair(pair, MM=False) == resultant
    assert rhythm_pair(pair[::-1]) == resultant


@pytest.mark.parametrize('a', range(1, 13))
def test_every_small_pair_is_a_resultant_or_a_refusal(a):
    for b in range(1, 13):
        if gcd(a, b) == 1:
            assert rhythm_pair((a, b)) == by_counting(a, b)
        else:
            with pytest.raises(ValueError, match='is not a rhythm pair'):
                rhythm_pair((a, b))


@pytest.mark.parametrize('pair, factor, use', [
    ((21, 7), 7, (3, 1)), ((34, 32), 2, (17, 16)), ((26, 13), 13, (2, 1)),
    ((np.int64(21), np.int64(7)), 7, (3, 1)), ((5, 5), 5, (1, 1)),
])
@pytest.mark.parametrize('make', [
    RhythmPair, rhythm_pair, lambda p: rhythm_pair(p, MM=False)])
def test_two_numbers_with_a_common_factor_are_refused(make, pair, factor, use):
    with pytest.raises(ValueError) as e:
        make(pair)
    said = str(e.value)
    assert f'({pair[0]}, {pair[1]}) is not a rhythm pair' in said
    assert f'divisible by {factor}' in said
    assert f'repeated {factor} times' in said and f'Use {use}' in said
    # the remedy is the rhythm that was repeated
    a, b = int(pair[0]), int(pair[1])
    once = tuple(factor * d for d in by_counting(*use))
    assert by_counting(a, b) == once * factor
    assert RhythmPair(use).beats == by_counting(*use)


def test_three_numbers_are_left_alone():
    # one cycle of 3 * 5 * 7 units, each number a period
    rp = RhythmPair((3, 5, 7))
    assert rp.product == 105 and rp.products == (35, 21, 15)
    attacks = [t for t in range(106) if not (t % 3 and t % 5 and t % 7)]
    assert rp.beats == tuple(y - x for x, y in zip(attacks, attacks[1:]))
    # a shared factor is not refused: 2 * 3 * 4 = 24 units, twice the lcm
    assert rhythm_pair((2, 3, 4), MM=False) == (2, 1, 1, 2, 2, 1, 1, 2) * 2


@pytest.mark.parametrize('bad, error', [
    ((0, 3), ValueError), ((-3, 4), ValueError), ((), ValueError),
    ((np.int64(-3), 4), ValueError), ((False, 3), TypeError),
    ((True, 4), TypeError), ((3.0, 4), TypeError), ((2.5, 4), TypeError),
    ((np.float32(3), 4), TypeError), ((float('nan'), 4), TypeError),
    ((F(3), 4), TypeError), ((Decimal(3), 4), TypeError), ('34', TypeError),
])
@pytest.mark.parametrize('make', [RhythmPair, rhythm_pair])
def test_a_number_that_counts_no_beats_is_refused(make, bad, error):
    with pytest.raises(error, match='rhythm pair (takes|needs)'):
        make(bad)


def test_a_tree_is_not_a_tuple_of_periods():
    with pytest.raises(TypeError, match='RhythmTree'):
        RhythmPair(RhythmTree(subdivisions=(3, 4)))


def test_numpy_numbers_do_not_overflow():
    rp = RhythmPair((np.int8(16), np.int8(17)))
    assert rp.product == 272
    assert sum(rp.beats) == 272
    assert rp.lst == (16, 17) and all(type(x) is int for x in rp.lst)
