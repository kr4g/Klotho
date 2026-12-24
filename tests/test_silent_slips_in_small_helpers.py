"""Small helpers that answered wrongly in silence, each with a hand value."""
from fractions import Fraction as F

import numpy as np
import pytest
import sympy as sp

from klotho.chronos import RhythmTree
from klotho.chronos.rhythm_trees.algorithms import auto_subdiv
from klotho.tonos.tonality import Key
from klotho.topos.collections.sets import Operations, Sieve
from klotho.utils.algorithms import (
    ratio_from_generator_coords, ratio_from_monzo, ratio_from_prime_coords,
)


# ------------------------------------------------------- exponents and a basis

def test_a_monzo_needs_one_exponent_for_each_prime():
    assert ratio_from_monzo([-2, 0, 1], [2, 3, 5]) == F(5, 4)
    assert ratio_from_monzo(sp.Matrix([-2, 0, 1]), (2, 3, 5)) == F(5, 4)
    assert ratio_from_monzo(np.array([-2, 0, 1]), [2, 3, 5]) == F(5, 4)
    # 5/4 lost its 5 and came back as 1/4.
    with pytest.raises(ValueError, match='one exponent for each prime.*3 .*2 primes'):
        ratio_from_monzo([-2, 0, 1], [2, 3])
    with pytest.raises(ValueError, match='one exponent for each prime'):
        ratio_from_monzo([-1, 1], [2, 3, 5])
    with pytest.raises(ValueError, match='one exponent for each prime'):
        ratio_from_prime_coords([2, 3], [-2, 0, 1])


def test_generator_coordinates_need_one_exponent_for_each_generator():
    gens = ['2/1', '5/4', '6/5']
    assert ratio_from_generator_coords(gens, [0, 1, 1]) == F(3, 2)
    assert ratio_from_generator_coords(gens, sp.Matrix([1, -1, 0])) == F(8, 5)
    for coords in ([1], [0, 1, 1, 1], []):
        with pytest.raises(ValueError, match='one exponent for each generator'):
            ratio_from_generator_coords(gens, coords)


def test_half_an_exponent_is_refused_and_not_cut_down():
    with pytest.raises(ValueError, match='whole'):
        ratio_from_monzo([0.5, 0], [2, 3])
    with pytest.raises(ValueError, match='whole'):
        ratio_from_generator_coords([2, 3], [1, 1.5])


# ------------------------------------------------------------------ auto_subdiv

def test_a_rest_as_successor_counts_by_its_size():
    assert auto_subdiv((3, -4, 5)) == (
        (3, (1, 1, 1, 1)), (-4, (1, 1, 1, 1, 1)), (5, (1, 1, 1)))
    assert auto_subdiv((-2,)) == ((-2, (1, 1)),)


def test_the_result_with_a_rest_is_a_rhythm():
    rt = RhythmTree(meas='12/8', subdivisions=auto_subdiv((3, -4, 5)))
    # 3 and 5 twelfths are cut in 4 and 3; the 4 between them is silent.
    assert rt.durations == ((F(3, 32),) * 4 + (F(-1, 10),) * 5
                            + (F(5, 24),) * 3)


# ------------------------------------------------------------------ from_ratios

def test_a_float_ratio_is_read_as_it_is_written():
    rt = RhythmTree.from_ratios((0.1, 0.2))
    assert str(rt.meas) == '3/10'
    assert rt.subdivisions == (1, 2)
    assert rt.durations == (F(1, 10), F(1, 5))
    assert RhythmTree.from_ratios((0.5, -0.25)).durations == (F(1, 2), F(-1, 4))
    assert RhythmTree.from_ratios(('1/3', F(1, 6))).durations == (F(1, 3), F(1, 6))


@pytest.mark.parametrize('bad', [
    1 / 3, float('nan'), float('inf'), None, 'x', '1/0'], ids=repr)
def test_a_ratio_that_cannot_be_written_is_refused_by_name(bad):
    with pytest.raises(ValueError, match='ratio'):
        RhythmTree.from_ratios((F(1, 2), bad))


# ------------------------------------------------------------------------ sieve

def test_the_complement_of_a_sieve_reaches_its_upper_end():
    assert Sieve(2, 0, 9).compl == {1, 3, 5, 7, 9}
    assert Sieve(2, 0, 10).compl == {1, 3, 5, 7, 9}
    assert (~Sieve(3, 1, 0)) == {0}
    assert Sieve(3, 1, -1).compl == set()


@pytest.mark.parametrize('modulus, residue, N', [
    (1, 0, 12), (2, 1, 12), (5, 3, 23), (7, -2, 40), (12, 0, 255)])
def test_a_sieve_and_its_complement_make_the_whole_range(modulus, residue, N):
    sieve = Sieve(modulus, residue, N)
    assert sieve.S | sieve.compl == set(range(N + 1))
    assert not sieve.S & sieve.compl
    sieve.N = N + 5
    assert sieve.S | ~sieve == set(range(N + 6))


def test_there_are_no_classes_modulo_zero():
    for S in ({1, 2}, set()):
        with pytest.raises(ValueError, match='modulus other than zero'):
            Operations.congruent(S, 0, 1)


# --------------------------------------------------- letters of applied chords

@pytest.mark.parametrize('tonic, symbol, spelled', [
    ('C4', 'V7/bIII', 'Bb4 D5 F5 Ab5'),       # the V7 of E flat
    ('C4', 'viio7/bIII', 'D5 F5 Ab5 Cb6'),
    ('C4', 'V7/bVI', 'Eb5 G5 Bb5 Db6'),       # the V7 of A flat
    ('C4', 'V/bII', 'Ab4 C5 Eb5'),
    ('C4', 'V7/V/bIII', 'F5 A5 C6 Eb6'),      # two steps from E flat
    ('Eb4', 'V7/V', 'F5 A5 C6 Eb6'),          # the V7 of B flat
    ('Eb4', 'V7/IV', 'Eb5 G5 Bb5 Db6'),
    ('Bb3', 'V7/IV', 'Bb4 D5 F5 Ab5'),
    ('F4', 'V7/IV', 'F5 A5 C6 Eb6'),
    ('F#4', 'V/V', 'G#5 B#5 D#6'),            # sharps stay where they belong
    ('C4', 'V7/iii', 'B4 D#5 F#5 A5'),
    ('C4', 'V7/V', 'D5 F#5 A5 C6'),
])
def test_an_applied_chord_is_spelled_from_the_chord_it_is_applied_to(
        tonic, symbol, spelled):
    assert Key(tonic).spell(symbol) == spelled


def test_an_applied_chord_has_the_letters_of_the_chord_in_its_own_key():
    """V7/bIII of C and V7 of E flat are one chord with one spelling."""
    pairs = {'bIII': 'Eb4', 'bVI': 'Ab4', 'bVII': 'Bb4', 'IV': 'F4'}
    for target, tonic in pairs.items():
        for head in ('V7', 'viio7', 'ii', 'IV', 'bII'):
            assert (Key('C4').spell(f'{head}/{target}').split()
                    == Key(tonic).spell(head).split())


def test_a_chord_applied_to_an_explicit_chord_counts_from_its_pitch_name():
    key = Key('C4')
    key._chords = {'X': key['bIII']}
    assert key.root_of('X').pitchclass == 'D#'
    assert key.spell('V7/X') == 'A#4 C##5 E#5 G#5'
