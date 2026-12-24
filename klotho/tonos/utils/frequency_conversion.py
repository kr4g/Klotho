from klotho.utils.data_structures.enums import DirectValueEnumMeta, Enum
from collections import namedtuple
import math
import numbers
import re
import numpy as np
from enum import member

A4_Hz   = 440.0
A4_MIDI = 69

__all__ = [
    'PITCH_CLASSES',
    'freq_to_midicents',
    'midicents_to_freq',
    'midicents_to_pitchclass',
    'freq_to_pitchclass',
    'pitchclass_to_freq',
    'A4_Hz',
    'A4_MIDI'
]

class PITCH_CLASSES(Enum, metaclass=DirectValueEnumMeta):
  """Enumeration of pitch classes for 12-TET with both sharp and flat naming."""
  @member
  class N_TET_12(Enum, metaclass=DirectValueEnumMeta):
    """Pitch-class values for 12-TET; sharp and flat spellings map to the same value."""
    C  = 0
    Cs = 1
    Db = 1
    D  = 2
    Ds = 3
    Eb = 3
    E  = 4
    Es = 5
    Fb = 4
    F  = 5
    Fs = 6
    Gb = 6
    G  = 7
    Gs = 8
    Ab = 8
    A  = 9
    As = 10
    Bb = 10
    B  = 11
    Bs = 0
  
    @member
    class names:
      """Canonical 12-TET note-name spellings (``as_sharps`` / ``as_flats``)."""
      as_sharps = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
      as_flats  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']


_PitchclassResult = namedtuple('result', ['pitchclass', 'octave', 'cents_offset'])
# hoisted: namedtuple() generates a class via exec — doing that per call
# cost ~300us under every pitch materialization

def freq_to_midicents(frequency: float) -> float:
  """
  Convert a frequency in Hertz to MIDI cents notation.

  MIDI cents combine MIDI note numbers with cent offsets. A value of
  6900 corresponds to A4 (440 Hz). Each increment of 100 is one
  12-TET semitone; non-multiples of 100 indicate microtonal pitches.

  Parameters
  ----------
  frequency : float
      The frequency in Hertz.

  Returns
  -------
  float
      The MIDI cent value.

  Examples
  --------
  >>> freq_to_midicents(440.0)
  6900.0
  """
  return 100 * (12 * math.log2(frequency / A4_Hz) + A4_MIDI)

def midicents_to_freq(midicents: float) -> float:
  """
  Convert MIDI cents back to a frequency in Hertz.

  Parameters
  ----------
  midicents : float
      The MIDI cent value (e.g., 6900 for A4).

  Returns
  -------
  float
      The corresponding frequency in Hertz.

  Examples
  --------
  >>> midicents_to_freq(6900)
  440.0
  """
  return A4_Hz * (2 ** ((midicents - A4_MIDI * 100) / 1200.0))

def midicents_to_pitchclass(midicents: float) -> namedtuple:
  """
  Convert MIDI cents to a pitch class with octave and cents offset.

  Parameters
  ----------
  midicents : float
      The MIDI cent value.

  Returns
  -------
  namedtuple
      A named tuple with fields ``pitchclass``, ``octave``, and
      ``cents_offset``.
  """
  result = _PitchclassResult
  PITCH_LABELS = PITCH_CLASSES.N_TET_12.names.as_sharps
  midi = midicents / 100
  midi_round = round(midi)
  note_index = int(midi_round) % len(PITCH_LABELS)
  octave = int(midi_round // len(PITCH_LABELS)) - 1  # MIDI starts from C-1
  pitch_label = PITCH_LABELS[note_index]
  cents_diff = (midi - midi_round) * 100
  return result(pitch_label, octave, round(cents_diff, 4))
  # return Pitch(pitch_label, octave, round(cents_diff, 4))
  
def freq_to_pitchclass(freq: float, cent_round: int = 4) -> namedtuple:
    """
    Convert a frequency in Hertz to a pitch class with octave and cents offset.

    Parameters
    ----------
    freq : float
        The frequency in Hertz.
    cent_round : int, optional
        Decimal places for rounding the cents offset. Default is 4.

    Returns
    -------
    namedtuple
        A named tuple with fields ``pitchclass``, ``octave``, and
        ``cents_offset``.
    """
    result = _PitchclassResult
    PITCH_LABELS = PITCH_CLASSES.N_TET_12.names.as_sharps
    n_PITCH_LABELS = len(PITCH_LABELS)
    midi = A4_MIDI + n_PITCH_LABELS * math.log2(freq / A4_Hz)
    midi_round = round(midi)
    note_index = int(midi_round) % n_PITCH_LABELS
    octave = int(midi_round // n_PITCH_LABELS) - 1  # MIDI starts from C-1
    pitch_label = PITCH_LABELS[note_index]
    cents_diff = (midi - midi_round) * 100
    
    return result(pitch_label, octave, round(cents_diff, cent_round))

_NATURAL_SEMITONES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
_PITCH_CLASS_NAME = re.compile(r'([A-G])(#{0,2}|b{0,2})')

def _semitones_above_c(pitchclass) -> int:
    """Semitones from the C of the same octave number to *pitchclass*.

    Below 0 for ``Cb`` and above 11 for ``B#``: the octave number belongs to
    the letter, so ``Cb4`` is the note below ``C4``.
    """
    match = (_PITCH_CLASS_NAME.fullmatch(pitchclass)
             if isinstance(pitchclass, str) else None)
    if match is not None:
        letter, accidental = match.groups()
        return (_NATURAL_SEMITONES[letter]
                + accidental.count('#') - accidental.count('b'))
    if isinstance(pitchclass, numbers.Real) and not isinstance(pitchclass, bool):
        raise ValueError(
            f"Invalid pitch class: {pitchclass} is a number, and a pitch name "
            f"is text such as 'C4'. For a MIDI note number use "
            f"Pitch.from_midi({pitchclass}); for a frequency in hertz use "
            f"Pitch.from_freq({pitchclass})."
        )
    if isinstance(pitchclass, str):
        fixed = pitchclass[:1].upper() + pitchclass[1:]
        if fixed != pitchclass and _PITCH_CLASS_NAME.fullmatch(fixed):
            raise ValueError(
                f"Invalid pitch class: {pitchclass!r}. Note letters are upper "
                f"case, because a lower-case b is a flat: write {fixed!r}."
            )
    raise ValueError(
        f"Invalid pitch class: {pitchclass!r}. Write a letter A to G in upper "
        f"case, then up to two sharps '#' or two flats 'b': 'C', 'F#', 'Bb', "
        f"'E#', 'Cb', 'C##', 'Dbb'."
    )

def pitchclass_to_freq(pitchclass: str, octave: int = 4, cent_offset: float = 0.0, hz_round: int = 4, A4_Hz=A4_Hz, A4_MIDI=A4_MIDI):
    """
    Convert a pitch class name to a frequency in Hertz.

    Parameters
    ----------
    pitchclass : str
        Pitch class name: a letter ``A`` to ``G`` in upper case with up to
        two sharps or two flats (e.g., ``"C"``, ``"F#"``, ``"Bb"``, ``"E#"``,
        ``"Dbb"``).
    octave : int, optional
        Octave number of the letter, whatever its accidentals: ``Cb`` in
        octave 4 is the note below C4. Default is 4.
    cent_offset : float, optional
        Microtonal offset in cents. Default is 0.0.
    hz_round : int or None, optional
        Decimal places for rounding the result; ``None`` for no rounding.
        Default is 4.
    A4_Hz : float, optional
        Reference frequency for A4. Default is 440.0.
    A4_MIDI : int, optional
        MIDI note number for A4. Default is 69.

    Returns
    -------
    float
        The frequency in Hertz.

    Raises
    ------
    ValueError
        If *pitchclass* is not such a name. The message says how to write it.
    """
    note_index = _semitones_above_c(pitchclass)

    midi = note_index + (octave + 1) * 12
    midi = midi - A4_MIDI
    midi = midi + cent_offset / 100
    frequency = A4_Hz * (2 ** (midi / 12))
    return frequency if hz_round is None else round(frequency, hz_round)
