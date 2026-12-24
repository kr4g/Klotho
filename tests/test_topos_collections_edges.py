"""Pattern's terminal value, generated collections below 1, partition variance,
and a combination set that reads the same in every session.

Docket: GEN-8, GEN-14, GEN-7, and the CombinationSet order finding (CAND-81).
Expected values are worked by hand.
"""

import os
import subprocess
import sys
from fractions import Fraction as F
from itertools import islice

import pytest

from klotho.topos import CombinationSet, PartitionSet, Pattern
from klotho.topos.collections.sets import GenCol


# --- Pattern(end=) -----------------------------------------------------------

@pytest.mark.parametrize('end', [0, 0.0, '', ()])
def test_a_false_looking_terminal_value_ends_the_pattern(end):
    assert list(islice(Pattern([1, 2], end=end), 5)) == [1, 2, end, end, end]


@pytest.mark.parametrize('end', [False, None])
def test_no_terminal_value_cycles(end):
    assert list(islice(Pattern([1, 2], end=end), 5)) == [1, 2, 1, 2, 1]


def test_a_pattern_as_terminal_value_takes_over():
    assert list(islice(Pattern([1, 2], end=Pattern([7, 8])), 6)) == [1, 2, 7, 8, 7, 8]


# --- GenCol ------------------------------------------------------------------

def test_a_generator_below_one_is_raised_into_the_period():
    # descending fifths: 1, 2/3, 4/9, 8/27 -> times 1, 2, 4, 4
    gc = GenCol('2/3', 2, 3)
    assert gc.normalized_collection == [F(1), F(4, 3), F(16, 9), F(32, 27)]
    assert gc.steps == {F(32, 27), F(9, 8), F(4, 3)}     # 1 32/27 4/3 16/9 (2)


def test_a_generator_above_one_is_unchanged():
    assert GenCol('3/2', 2, 3).normalized_collection == [F(1), F(3, 2), F(9, 8), F(27, 16)]


@pytest.mark.parametrize('kwargs, name', [
    (dict(generator=0), 'generator'), (dict(generator='-3/2'), 'generator'),
    (dict(period=1), 'period'), (dict(period='1/2'), 'period'), (dict(period=0), 'period'),
])
def test_values_that_can_never_reach_the_period_are_refused(kwargs, name):
    with pytest.raises(ValueError, match=name):
        GenCol(**kwargs)


# --- PartitionSet ------------------------------------------------------------

@pytest.mark.parametrize('n, k', [(20, 6), (23, 7), (15, 5)])
def test_equal_variances_are_equal_numbers(n, k):
    data = PartitionSet(n, k).data
    exact = [F(k * sum(x * x for x in p) - n * n, k * k) for p in data['partition']]
    assert len(set(data['variance'])) == len(set(exact)) < len(exact)
    assert [F(v).limit_denominator(k * k) for v in data['variance']] == exact


def test_partition_variance_by_hand():
    # (6, 1, 1): mean 8/3; squares 38; 38/3 - 64/9 = 50/9
    assert PartitionSet(8, 3).data['variance'][0] == 50 / 9


# --- CombinationSet ----------------------------------------------------------

def test_combos_read_the_same_in_every_session():
    code = ("from klotho.topos import CombinationSet as C\n"
            "print(C(('D', 'B', 'A', 'C'), 2))")
    seen = {subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True,
                           env={**os.environ, 'PYTHONHASHSEED': str(seed)}).stdout
            for seed in range(3)}
    assert len(seen) == 1
    assert "{('A', 'B'), ('A', 'C'), ('A', 'D'), ('B', 'C'), ('B', 'D'), ('C', 'D')}" in seen.pop()


def test_combos_still_behave_as_a_set():
    combos = CombinationSet((3, 1, 2), 2).combos
    assert combos == {(1, 2), (1, 3), (2, 3)}
    assert (1, 3) in combos and (3, 1) not in combos
    assert combos & {(1, 2), (9, 9)} == {(1, 2)}
    assert list(CombinationSet((1, 1, 2), 2).combos) == [(1, 1), (1, 2)]
