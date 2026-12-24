"""PartitionSet, Sieve, Norg.inf and interval_vector on empty, zero and
negative input. Expected values are counted by hand or by a plain formula."""
from fractions import Fraction
from itertools import combinations

import numpy as np
import pytest

from klotho.topos.collections.sequences import Norg
from klotho.topos.collections.sets import Operations, PartitionSet, Sieve


# --- PartitionSet -----------------------------------------------------------

@pytest.mark.parametrize("n, k", [(3, 5), (1, 2)])
def test_no_way_to_split_is_an_empty_answer(n, k):
    ps = PartitionSet(n, k)
    assert ps.partitions == ()
    assert list(ps.data.columns) == ['partition', 'unique_count', 'span', 'variance']
    assert len(ps.data) == 0
    assert ps.mean == n / k
    assert str(ps) and repr(ps)
    assert ps.data['variance'].dtype == PartitionSet(4, 2).data['variance'].dtype


@pytest.mark.parametrize("n, k, name", [
    (0, 0, 'n'), (0, 3, 'n'), (-2, 1, 'n'), (3, 0, 'k'), (4, -1, 'k')])
def test_a_partition_of_nothing_or_into_nothing_is_refused_by_name(n, k, name):
    with pytest.raises(ValueError, match=rf"PartitionSet needs {name} to be at least 1"):
        PartitionSet(n, k)


@pytest.mark.parametrize("n, k, name", [
    (3.5, 2, 'n'), ('4', 2, 'n'), (4, None, 'k'), (4, Fraction(5, 2), 'k'), (float('nan'), 2, 'n'),
    (4, float('inf'), 'k')])
def test_a_size_that_is_not_whole_is_refused_by_name(n, k, name):
    with pytest.raises((TypeError, ValueError), match=rf"PartitionSet needs {name} to be a whole number"):
        PartitionSet(n, k)


def test_partitions_that_exist_are_unchanged():
    assert PartitionSet(4, 2).partitions == ((3, 1), (2, 2))
    assert PartitionSet(np.int64(4), 2.0).partitions == ((3, 1), (2, 2))
    assert PartitionSet(3, 3).partitions == ((1, 1, 1),)


# --- Sieve ------------------------------------------------------------------

@pytest.mark.parametrize("modulus, residue", [(4, -2), (4, 2), (4, 6), (4, -6), (3, 0), (3, -3), (7, 20), (1, 5), (5, -1)])
@pytest.mark.parametrize("N", [0, 1, 12, 255])
def test_a_residue_names_a_class_whatever_its_spelling(modulus, residue, N):
    expected = {x for x in range(N + 1) if (x - residue) % modulus == 0}
    sieve = Sieve(modulus, residue, N)
    assert sieve.S == expected
    assert sieve.congr == expected
    assert sieve.r == residue % modulus


def test_the_sieve_stays_in_its_class_when_the_bound_moves():
    sieve = Sieve(4, -2, 5)
    sieve.N = 12
    assert sieve.S == sieve.congr == {2, 6, 10}


def test_two_spellings_of_one_sieve_combine_alike():
    assert (Sieve(4, -1, 20) & Sieve(3, 0, 20)) == (Sieve(4, 3, 20) & Sieve(3, 0, 20)) == {3, 15}


@pytest.mark.parametrize("modulus", [0, -3])
def test_a_modulus_below_one_is_refused_by_name(modulus):
    with pytest.raises(ValueError, match="Sieve needs modulus to be at least 1"):
        Sieve(modulus, 0, 12)


@pytest.mark.parametrize("args, name", [((1.5, 0), 'modulus'), ((4, 2.5), 'residue'), (('4', 0), 'modulus')])
def test_a_fractional_sieve_is_refused_by_name(args, name):
    # np.arange cut 1.5, 3.0, 4.5 to whole numbers in int(), so S and compl disagreed.
    with pytest.raises((TypeError, ValueError), match=f"Sieve needs {name} to be a whole number"):
        Sieve(*args)


def test_congruent_reads_the_residue_as_a_class():
    S = {-2, 0, 1, 2, 3, 6}
    assert Operations.congruent(S, 4, 2) == Operations.congruent(S, 4, -2) == {-2, 2, 6}
    assert Operations.congruent(S, 4, 6) == {-2, 2, 6}


# --- Norg.inf ---------------------------------------------------------------

# Norgard's series from its published recurrence: a(2n) = -a(n), a(2n+1) = a(n) + 1.
FIRST = [0, 1, -1, 2, 1, 0, -2, 3, -1, 2, 0, 1, 2, -1, -3, 4]


@pytest.mark.parametrize("size", range(0, 17))
def test_every_length_is_a_prefix_of_the_series(size):
    got = Norg.inf(size=size)
    assert got.tolist() == FIRST[:size]
    assert got.shape == (size,) and got.dtype.kind == 'i'


@pytest.mark.parametrize("start, step", [(0, 1), (3, 1), (0, 2), (5, 0)])
def test_an_empty_run_is_an_empty_integer_array(start, step):
    got = Norg.inf(start=start, size=0, step=step)
    assert got.tolist() == [] and got.dtype.kind == 'i'


# --- interval_vector --------------------------------------------------------

def _by_definition(pitches, modulus):
    classes = {p % modulus for p in pitches}
    vector = [0] * (modulus // 2)
    for a, b in combinations(classes, 2):
        vector[min((a - b) % modulus, (b - a) % modulus) - 1] += 1
    return vector


@pytest.mark.parametrize("pitches, modulus, expected", [
    ({0, 12}, 12, [0, 0, 0, 0, 0, 0]),            # one pitch class, no interval
    ({0, 1, 12}, 12, [1, 0, 0, 0, 0, 0]),
    ({0, 24}, 12, [0, 0, 0, 0, 0, 0]),
    ({0, 18}, 12, [0, 0, 0, 0, 0, 1]),            # a tritone
    ({60, 64, 67, 72}, 12, [0, 0, 1, 1, 1, 0]),   # a major triad with the octave
    ({0, 4, 7}, 12, [0, 0, 1, 1, 1, 0]),
    ({-5, 0, 30}, 12, [1, 0, 0, 0, 1, 1]),        # classes 7, 0, 6
    ({0, 7, 3}, 7, [0, 0, 1]),
    ({0, 1}, 1, []),
    (set(), 12, [0] * 6),
])
def test_intervals_are_counted_between_pitch_classes(pitches, modulus, expected):
    assert Operations.interval_vector(pitches, modulus).tolist() == expected
    assert _by_definition(pitches, modulus) == expected


def test_the_vector_does_not_change_when_a_pitch_moves_by_an_octave():
    for chord in combinations(range(12), 4):
        plain = Operations.interval_vector(set(chord)).tolist()
        assert plain == _by_definition(chord, 12)
        assert Operations.interval_vector({chord[0] + 24, *chord[1:]}).tolist() == plain


@pytest.mark.parametrize("args, name", [(({0, 1}, 0), 'modulus'), (({0, 1}, -12), 'modulus')])
def test_a_vector_without_a_modulus_is_refused(args, name):
    with pytest.raises(ValueError, match=f"interval_vector needs {name} to be at least 1"):
        Operations.interval_vector(*args)


def test_a_fractional_pitch_is_refused():
    with pytest.raises(ValueError, match="interval_vector needs .* to be a whole number, got 0.5"):
        Operations.interval_vector({0.5, 2})
