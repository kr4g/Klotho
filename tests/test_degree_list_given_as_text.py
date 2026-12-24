"""A string where a list belongs is refused, not read one character at a time.

``Chord('135')`` used to be the chord 1, 3, 5 with no message.
"""
import numpy as np
import pytest

from klotho.tonos import (AbsolutePitchCollection, Chord, PitchCollection,
                          RelativePitchCollection, Scale, Voicing)


@pytest.mark.parametrize("make, name", [
    (Chord, 'Chord'), (Scale, 'Scale'), (Voicing, 'Voicing'),
    (RelativePitchCollection, 'RelativePitchCollection'),
    (RelativePitchCollection.from_intervals, 'RelativePitchCollection'),
    (PitchCollection.from_degrees, 'RelativePitchCollection'),
    (PitchCollection.from_intervals, 'RelativePitchCollection'),
])
@pytest.mark.parametrize("text", ['135', '5/4', '3', '', np.str_('135')])
def test_a_string_of_degrees_is_refused(make, name, text):
    with pytest.raises(TypeError) as info:
        make(text)
    msg = str(info.value)
    assert msg.startswith(name) and repr(text) in msg and 'list' in msg


@pytest.mark.parametrize("make", [
    lambda s: PitchCollection.from_degrees(s, mode='setclass'),
    lambda s: PitchCollection.from_intervals(s, mode='setclass'),
    lambda s: RelativePitchCollection.from_setclass(s),
])
def test_a_string_of_pitch_classes_is_refused(make):
    with pytest.raises(TypeError, match='list'):
        make('047')


@pytest.mark.parametrize("text", ['C4', 'CEG'])
def test_a_string_of_pitches_is_refused(text):
    with pytest.raises(TypeError, match='list') as info:
        AbsolutePitchCollection(text)
    assert repr([text]) in str(info.value)


def test_bytes_are_refused_too():
    with pytest.raises(TypeError, match='list'):
        Chord(b'135')


def test_lists_of_strings_are_unchanged():
    assert Chord(['1', '3', '5']).degrees == [1, 1.25, 1.5]
    assert Scale(('1/1', '3/2')).degrees == [1, 1.5]
    assert len(AbsolutePitchCollection(['C4', 'E4'])) == 2
    assert Chord([]).degrees == [] and Voicing(()).degrees == []
