"""A transposition multiplies the frequency; it does not round it.

``Pitch.transpose`` and ``Tonality.rooted`` used to rebuild the pitch from a
note name and a rounded cents offset, to four decimals of a hertz, so chained
transpositions drifted. Expected values are products written out here.
"""
from fractions import Fraction as F
from itertools import product

import pytest

from klotho.tonos import Chord, Pitch, Scale, Tonality, Voicing
from klotho.tonos.pitch.pitch_collections import AbsolutePitchCollection
from klotho.tonos.types import cent

RATIOS = ['3/2', '5/4', '6/5', '7/4', '9/8', '45/32', '81/80', '16/15']


def test_a_transposed_frequency_is_the_product():
    p = Pitch('A1')                                   # 55 Hz, exact
    assert p.transpose('81/80').freq == 55.0 * 81 / 80
    assert p.transpose(cent(1)).freq == 55.0 * 2.0 ** (1 / 1200)
    assert p.equave_shift(-3).freq == 55.0 / 8


def test_cancelling_transpositions_return_the_same_pitch():
    broken = [(name, octave, r)
              for name, octave, r in product(['C', 'C#', 'E', 'G', 'A#'], range(0, 8), RATIOS)
              if Pitch(name, octave).transpose(r).transpose(1 / F(r)) != Pitch(name, octave)]
    assert broken == []


def test_two_spellings_of_one_interval_reach_the_same_pitch():
    broken = [(name, octave, r, s)
              for name, octave in product(['C', 'C#', 'E', 'G', 'A#'], range(0, 8))
              for r, s in product(RATIOS, RATIOS)
              if (Pitch(name, octave).transpose(r).transpose(s)
                  != Pitch(name, octave).transpose(F(r) * F(s)))]
    assert broken == []


def test_a_long_chain_does_not_drift():
    # Fifty syntonic commas up, then the same fifty down.
    p = Pitch('C2')
    q = p
    for _ in range(50):
        q = q.transpose('81/80')
    assert q.freq == pytest.approx(p.freq * (81 / 80) ** 50, rel=1e-13)
    for _ in range(50):
        q = q.transpose('80/81')
    assert q == p


def test_cents_steps_add_up():
    p = Pitch('E3')
    q = p
    for _ in range(12):
        q = q.transpose(cent(33.3))
    assert q == p.transpose(cent(12 * 33.3))


def test_the_name_still_says_what_sounds():
    q = Pitch('A4').transpose('3/2')
    assert (q.pitchclass, q.octave) == ('E', 5)
    assert q.cents_offset == pytest.approx(1.955, abs=1e-3)
    assert q.partial == Pitch('A4').partial
    assert type(q.freq) is float


@pytest.mark.parametrize("make", [
    lambda: Scale(['1/1', '9/8', '5/4']),
    lambda: Chord(['1/1', '5/4', '3/2']),
    lambda: Voicing(['1/1', '5/4', '3/2']),
    lambda: AbsolutePitchCollection(['C1', 'E1', 'G1']),
], ids=['Scale', 'Chord', 'Voicing', 'Absolute'])
def test_a_collection_transposed_there_and_back_is_the_same_pitches(make):
    start = make()
    there = start
    for r in RATIOS:
        there = there.transpose(r)
    back = there
    for r in RATIOS:
        back = back.transpose(1 / F(r))
    assert list(back.pitches) == list(start.pitches)


def test_a_rerooted_tonality_carries_its_chords_by_the_exact_interval():
    t = Tonality('A1', chords={'X': Voicing(['1/1', '5/4'], reference_pitch='A1'),
                               'Y': Voicing(['1/1', '5/4'], reference_pitch='E2')})
    e2 = Pitch('E2').freq
    moved = t.rooted(Pitch('A1').transpose('81/80'))
    assert moved['X'].reference_pitch.freq == pytest.approx(55 * 81 / 80, rel=1e-15)
    assert moved['Y'].reference_pitch.freq == pytest.approx(e2 * 81 / 80, rel=1e-15)
    home = moved.rooted('A1')
    assert home['Y'].reference_pitch == Pitch('E2')
