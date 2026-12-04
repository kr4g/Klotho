"""Overnight T23: tonos pitch-collection defects AUD-58, AUD-61, TONOS-5.

Every expected value below is a hand calculation from the musical claim
(a perfect fifth is 3/2, an octave doubles the frequency, a tritave triples
it), never a value printed by the code under test.
"""
from fractions import Fraction
import math

import pytest

from klotho.tonos.chords.chord import Chord, Voicing
from klotho.tonos.pitch.pitch import Pitch
from klotho.tonos.pitch.pitch_collections import (
    AbsolutePitchCollection,
    RelativePitchCollection,
    _convert_degree,
)
from klotho.tonos.scales.scale import Scale
from klotho.tonos.types import cent, frequency, midi, midicent, partial, ratio

C4 = Pitch('C4').freq
E4 = Pitch('E4').freq
G4 = Pitch('G4').freq


# ---------------------------------------------------------------------------
# AUD-58: transpose(ratio(...)) on the degree-carrying collections
# ---------------------------------------------------------------------------

def _collections():
    return {
        'RelativePitchCollection': RelativePitchCollection(['1/1', '5/4', '3/2']),
        'Voicing': Voicing(['1/1', '5/4', '3/2']),
        'Scale': Scale(['1/1', '9/8', '5/4']),
        'Chord': Chord(['1/1', '5/4', '3/2']),
        'AbsolutePitchCollection': AbsolutePitchCollection(['C4', 'E4', 'G4']),
    }


@pytest.mark.parametrize('name', list(_collections()))
def test_aud58_transpose_by_typed_ratio_matrix(name):
    # The lowest member of every collection is C4; a fifth up is C4 * 3/2.
    out = _collections()[name].transpose(ratio('3/2'))
    assert out[0].freq == pytest.approx(C4 * 1.5, rel=1e-6)


@pytest.mark.parametrize('name', list(_collections()))
def test_aud58_transpose_by_typed_cent_matrix(name):
    out = _collections()[name].transpose(cent(700))
    # rel=1e-6 (~0.002 cents): Pitch.transpose, used by Scale/Chord/Absolute,
    # rounds the frequency to 4 decimals by design (Pitch.from_freq).
    assert out[0].freq == pytest.approx(C4 * 2 ** (700 / 1200), rel=1e-6)


@pytest.mark.parametrize('unit', [frequency(3), midi(3), midicent(3), partial(3)])
@pytest.mark.parametrize('name', list(_collections()))
def test_aud58_absolute_units_refused_like_pitch(name, unit):
    # A frequency / MIDI number / midicent / partial number is a position,
    # not an interval (AUD-58 asks for every typed unit in the matrix).
    # Pitch.transpose refuses them; every collection says the same.
    with pytest.raises(TypeError):
        Pitch('C4').transpose(unit)
    with pytest.raises(TypeError):
        _collections()[name].transpose(unit)


def test_aud58_voicing_ratio_transpose_stays_exact():
    v = Voicing(['1/1', '5/4', '3/2']).transpose(ratio('3/2'))
    assert v.degrees == [Fraction(3, 2), Fraction(15, 8), Fraction(9, 4)]
    assert all(type(d) is Fraction for d in v.degrees)


def test_aud58_relative_ratio_transpose_stays_exact():
    r = RelativePitchCollection(['1/1', '5/4', '3/2']).transpose(ratio('3/2'))
    assert r.degrees == [Fraction(3, 2), Fraction(15, 8), Fraction(9, 4)]
    assert all(type(d) is Fraction for d in r.degrees)


def test_aud58_cents_mode_voicing_takes_typed_ratio():
    v = Voicing([0.0, 400.0, 700.0], interval_type='cents').transpose(ratio('3/2'))
    fifth = 1200.0 * math.log2(1.5)  # 701.955 cents
    assert v.degrees == pytest.approx([fifth, 400.0 + fifth, 700.0 + fifth])


# ---------------------------------------------------------------------------
# AUD-61: AbsolutePitchCollection equave-cyclic indexing keeps the shift
# ---------------------------------------------------------------------------

def _triad(equave=2, reference_pitch=None):
    return AbsolutePitchCollection(['C4', 'E4', 'G4'], equave=equave,
                                   reference_pitch=reference_pitch)


def test_aud61_index_past_end_is_one_octave_up():
    assert _triad()[3].freq == pytest.approx(2 * C4, rel=1e-9)


def test_aud61_index_two_past_end_is_octave_up_e():
    assert _triad()[4].freq == pytest.approx(2 * E4, rel=1e-9)


def test_aud61_index_two_cycles_up_is_two_octaves_up():
    assert _triad()[6].freq == pytest.approx(4 * C4, rel=1e-9)


def test_aud61_negative_index_is_one_octave_down():
    assert _triad()[-1].freq == pytest.approx(G4 / 2, rel=1e-9)
    assert _triad()[-3].freq == pytest.approx(C4 / 2, rel=1e-9)


def test_aud61_tritave_equave_shifts_by_three():
    assert _triad(equave=3)[3].freq == pytest.approx(3 * C4, rel=1e-9)


def test_aud61_in_range_index_unchanged():
    t = _triad()
    assert [t[i].freq for i in range(3)] == pytest.approx([C4, E4, G4], rel=1e-9)


def test_aud61_cyclic_slice_climbs_registers():
    freqs = [p.freq for p in _triad()[0:6]]
    assert freqs == pytest.approx([C4, E4, G4, 2 * C4, 2 * E4, 2 * G4], rel=1e-9)


def test_aud61_sequence_index_climbs_registers():
    freqs = [p.freq for p in _triad()[[0, 3, 6]]]
    assert freqs == pytest.approx([C4, 2 * C4, 4 * C4], rel=1e-9)


def test_aud61_partial_follows_the_shift_with_reference():
    # With a reference pitch, a member's partial is freq / reference freq.
    p = _triad(reference_pitch='C4')[3]
    assert float(p.partial) == pytest.approx(2.0, rel=1e-9)


def test_aud61_agrees_with_relative_family():
    # The relative family's cyclic indexing (a separate code path) is the
    # independent reference: same notes, same register climb.
    rel = RelativePitchCollection(['1/1', '5/4', '3/2'], equave=2, reference_pitch='C4')
    ab = AbsolutePitchCollection([rel[i] for i in range(3)], equave=2)
    for i in range(-4, 9):
        assert ab[i].freq == pytest.approx(rel[i].freq, rel=1e-9), i


def test_aud61_non_cyclic_still_refuses_out_of_range():
    with pytest.raises(IndexError):
        AbsolutePitchCollection(['C4', 'E4', 'G4'])[3]


# ---------------------------------------------------------------------------
# TONOS-5: a slash-less integer string degree is an exact ratio
# ---------------------------------------------------------------------------

def test_tonos5_convert_degree_integer_string_is_fraction():
    d = _convert_degree('3')
    assert type(d) is Fraction
    assert d == Fraction(3, 1)


def test_tonos5_scale_with_integer_string_stays_exact():
    s = Scale(['1/1', '5/4', '3'])
    # '3' is the twelfth; octave-reduced it is the fifth, 3/2.
    assert s.degrees == [Fraction(1), Fraction(5, 4), Fraction(3, 2)]
    assert all(type(d) is Fraction for d in s.degrees)


def test_tonos5_chord_with_integer_string_stays_exact():
    c = Chord(['1/1', '5/4', '3'])
    assert c.degrees == [Fraction(1), Fraction(5, 4), Fraction(3, 2)]
    assert all(type(d) is Fraction for d in c.degrees)


def test_tonos5_voicing_with_integer_string_stays_exact():
    v = Voicing(['1/1', '5/4', '3'])
    assert v.degrees == [Fraction(1), Fraction(5, 4), Fraction(3)]
    assert all(type(d) is Fraction for d in v.degrees)


def test_tonos5_relative_collection_with_integer_strings_stays_exact():
    r = RelativePitchCollection(['1', '5/4', '3'])
    assert all(type(d) is Fraction for d in r.degrees)


def test_tonos5_from_intervals_integer_string_stays_exact():
    r = RelativePitchCollection.from_intervals(['2', '3/2'])
    assert r.degrees == [Fraction(1), Fraction(2), Fraction(3)]
    assert all(type(d) is Fraction for d in r.degrees)


def test_tonos5_cents_mode_strings_still_cents_floats():
    s = Scale(['0', '400', '700'], interval_type='cents')
    assert s.degrees == [0.0, 400.0, 700.0]
    assert all(type(d) is float for d in s.degrees)
