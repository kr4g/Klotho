"""Pitch names: every letter with up to two sharps or flats, and clear refusals.

A letter's octave number does not move with its accidentals: Cb4 is the note
a semitone below C4 (B3), and B#3 is C4. MIDI numbers are worked by hand from
C4 = 60; frequencies from A4 = 440 Hz, MIDI 69.
"""
import numpy as np
import pytest

from klotho.tonos import AbsolutePitchCollection, Chord, Key, Pitch, Scale, Tonality, Voicing
from klotho.tonos.utils.frequency_conversion import pitchclass_to_freq


def _hz(midi):
    return 440.0 * 2.0 ** ((midi - 69) / 12.0)


@pytest.mark.parametrize("name, midi", [
    ('E#4', 65), ('B#3', 60), ('Fb4', 64), ('Cb4', 59), ('Cbb4', 58),
    ('C##4', 62), ('F##4', 67), ('Abb4', 67), ('B##4', 73), ('Dbb-1', 0),
    ('C4', 60), ('F#4', 66), ('Gb4', 66), ('A4', 69),
])
def test_every_double_or_single_accidental_is_read(name, midi):
    p = Pitch(name)
    assert p.freq == pytest.approx(_hz(midi), abs=6e-5)
    assert p.midi == pytest.approx(midi, abs=0.02)
    assert str(p).startswith(f"Pitch({name},")
    assert p.at_octave(5).octave == 5


def test_enharmonic_spellings_are_the_same_pitch():
    assert Pitch('E#4') == Pitch('F4')
    assert Pitch('B#3') == Pitch('C4')
    assert Pitch('Cb4') == Pitch('B3')
    assert Pitch('C##4') == Pitch('D4')
    assert Pitch('Cb4-20c') == Pitch('B3-20c')
    assert pitchclass_to_freq('E#', 4) == pitchclass_to_freq('F', 4)


def test_the_names_a_key_prints_can_be_read_back():
    # spell() writes degree-correct letters, so it prints Cb, E# and Bbb.
    key = Key('Eb4')
    for symbol in ('bVI', 'i', 'bIII', 'viio7', 'bII'):
        for name, tone in zip(key.spell(symbol).split(), key[symbol]):
            assert abs(Pitch(name).cents_difference(tone)) < 60, (symbol, name)
    assert 'Cb' in key.spell('bVI')


def test_a_lower_case_letter_is_told_the_rule():
    for name, fixed in [('c4', "'C'"), ('b4', "'B'"), ('bb4', "'Bb'"), ('f#3', "'F#'")]:
        with pytest.raises(ValueError, match="upper case") as info:
            Pitch(name)
        assert fixed in str(info.value)
    with pytest.raises(ValueError, match="upper case"):
        Chord(['1/1']).root('c4')


@pytest.mark.parametrize("name", ['H4', 'h4', 'C###4', 'Cbbb4', 'C#b4', 'Do4', 'Cx4', 'notapitch'])
def test_an_unknown_name_is_told_the_accepted_spellings(name):
    with pytest.raises(ValueError, match="Invalid pitch class") as info:
        Pitch(name)
    msg = str(info.value)
    assert 'A to G' in msg and "'F#'" in msg and "'Bb'" in msg


@pytest.mark.parametrize("number", [60, 440.0, 0, 0.0, np.int64(60), np.float32(440)])
def test_a_number_is_pointed_at_from_midi_and_from_freq(number):
    with pytest.raises(ValueError) as info:
        Pitch(number)
    msg = str(info.value)
    assert f'Pitch.from_midi({number})' in msg and f'Pitch.from_freq({number})' in msg


@pytest.mark.parametrize("make", [
    lambda p: Chord(['1/1']).root(p), lambda p: Scale(reference_pitch=p),
    lambda p: Voicing(['1/1']).root(p),
    lambda p: AbsolutePitchCollection(['C4']).root(p), lambda p: Tonality(p),
])
def test_a_number_as_a_root_is_refused_where_it_is_given(make):
    with pytest.raises(ValueError, match="from_freq"):
        make(440.0)


@pytest.mark.parametrize("bad", ['', '   ', '4', [], ['C4'], True, b'C4'])
def test_anything_else_is_refused_rather_than_read_as_A4(bad):
    with pytest.raises(ValueError):
        Pitch(bad)


def test_no_name_is_still_a4():
    assert Pitch() == Pitch(None) == Pitch('A4')
    assert Pitch('C').octave == 4
