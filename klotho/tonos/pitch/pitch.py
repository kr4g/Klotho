from ..utils.frequency_conversion import pitchclass_to_freq, freq_to_pitchclass, freq_to_midicents, midicents_to_freq, A4_Hz, A4_MIDI
from ..utils.harmonics import partial_to_fundamental
from decimal import Decimal
from fractions import Fraction
from typing import Union
import math
import re

import numpy as np


# A pitch string: a pitch class, an optional octave, and an optional signed
# cents deviation (suffix ``c``, ``¢`` or ``cent(s)``), which may sit in
# parentheses as ``str(Pitch)`` prints it: ``'C4'``, ``'Bb-1'``,
# ``'E4-14c'``, ``'F#3+25.5c'``, ``'E4 (-13.69¢)'``. The sign on the cents is
# required: ``'E414c'`` cannot be split unambiguously.
_PITCH_STRING = re.compile(
    r"^\s*(?P<pc>[^\d+\-\s(]+)"
    r"\s*(?P<octave>-?\d+)?"
    r"(?:\s*\(?\s*(?P<cents>[+-](?:\d+(?:\.\d*)?|\.\d+))\s*(?:cents?|c|\u00a2)\s*\)?)?"
    r"\s*$"
)

# Pitch equality and hashing share one key: the distance from A4 counted in
# steps of 1/64 cent, to the nearest step. An exact key and not a tolerance,
# because only an equivalence relation can agree with a hash; so what matters is
# that no pitch people write sits half-way between two steps, where the last bit
# of the arithmetic would decide whether a note reached by two routes equals
# itself. Counted from A4, every tempered note sits exactly on a step. Written
# cents of up to six decimals cannot fall half-way (that takes seven), and
# just ratios do so only by accident. From C2 up a step is also wider than the
# rounding of ``freq``, so that ``Pitch.from_freq(p.freq) == p`` for a pitch
# written with cents; below that the four decimals can miss it.
_KEY_STEPS_PER_CENT = 64


def _transposition_interval(interval):
    """Normalize a transposition interval to ``('ratio', Fraction)`` or
    ``('cents', float)``, refusing what cannot be read safely.

    A bare float (``float``, numpy floating, ``Decimal``) is refused: it has
    no unit, and ``386.31`` (meant as cents) read as a ratio lands more
    than eight octaves up. Spell it ``cent(x)`` or ``ratio(x)``. A ratio must be
    positive.
    """
    from ..types import Cent, Ratio
    if isinstance(interval, Cent):
        return 'cents', float(interval.magnitude)
    if isinstance(interval, Ratio):
        mag = interval.magnitude
        # Ratio stores a 0-d numpy object array holding a Fraction.
        if hasattr(mag, 'item'):
            mag = mag.item()
        value = mag if isinstance(mag, Fraction) else Fraction(mag)
    elif isinstance(interval, (float, np.floating, Decimal)):
        raise TypeError(
            f"transpose({interval!r}): a bare number with a decimal point is "
            f"ambiguous -- it could be cents or a frequency ratio. Write "
            f"cent({interval!r}) for cents or ratio({interval!r}) for a "
            f"frequency ratio (from klotho.tonos import cent, ratio); an exact "
            f"ratio can also be a string such as '3/2'."
        )
    else:
        try:
            value = Fraction(interval)
        except (TypeError, ValueError, ArithmeticError) as exc:
            error = ValueError if isinstance(interval, str) else TypeError
            raise error(
                f"transpose({interval!r}): {type(interval).__name__} is not "
                f"an interval that can be read. Give a frequency ratio ('3/2', "
                f"a Fraction, an int or ratio(1.5)) or cents (cent(700))."
            ) from exc
    if value <= 0:
        raise ValueError(
            f"transpose({interval!r}): a transposition ratio must be positive; "
            f"for undertones use 1/n (e.g. '1/3'), and to go down use a ratio "
            f"below 1 (e.g. '2/3') or negative cents (e.g. cent(-702))."
        )
    return 'ratio', value

class Pitch:
    """
    A musical pitch with frequency, pitch class, octave, and partial information.

    Pitch represents a specific musical frequency with associated metadata including
    pitch class name, octave number, cents offset from equal temperament, and
    partial number for harmonic series calculations.

    Parameters
    ----------
    pitch_input : str or None, optional
        Pitch class name (e.g., ``"C"``, ``"F#"``), pitch with octave
        (e.g., ``"C4"``, ``"Bb-1"``), optionally followed by a signed cents
        deviation (e.g., ``"E4-14c"``, ``"F#3+25.5c"``, ``"E4 (-13.69¢)"``).
        The letter is upper case and takes up to two sharps or two flats;
        the octave number belongs to the letter, so ``"Cb4"`` is the note
        below ``"C4"``. An octave in the string overrides *octave*. ``None``
        (default) is A. For a number use :meth:`from_midi` or
        :meth:`from_freq`.
    octave : int, optional
        Octave number. Default is 4 (middle octave).
    cents_offset : float, optional
        Deviation from equal temperament in cents. Default is 0.0. Giving a
        nonzero value here and a deviation in the string is an error.
    partial : int, float, or Fraction, optional
        Partial number or frequency ratio. Default is 1 (fundamental).

    Notes
    -----
    A pitch built from a name has its frequency rounded to four decimals of a
    hertz, so ``Pitch("C4").freq`` is 261.6256 and not 261.6255653. That is
    under 0.01 cent from C1 up. Transposing keeps the exact product.

    Two pitches are equal when they lie within the same 1/64 of a cent, a
    difference nobody hears. So a note equals itself however it was reached:
    ``Pitch("C4").transpose(cent(400)) == Pitch("E4")``. The partial and the
    spelling (``C#`` or ``Db``) do not take part. Ordering and ``hash`` use
    the same measure, so equal pitches hash equal and dedupe in a ``set``.

    Examples
    --------
    >>> p = Pitch("C4")
    >>> p.freq
    261.6256

    >>> p = Pitch("A", 4, 0.0)
    >>> p.freq
    440.0

    >>> p = Pitch("C", 4, 14.0)
    >>> p.cents_offset
    14.0

    >>> p = Pitch.from_freq(880.0)
    >>> str(p)
    'Pitch(A5, 880.00 Hz)'
    """
    
    # _freq is what ``freq`` reports, four decimals for a named pitch. _exact is
    # the same frequency unrounded, for comparing and transposing.
    __slots__ = ('_pitchclass', '_octave', '_cents_offset', '_partial', '_freq',
                 '_exact')
    
    def __init__(self, pitch_input=None, octave=4, cents_offset=0.0, partial=1):
        if isinstance(pitch_input, str):
            match = _PITCH_STRING.match(pitch_input)
            if match is None:
                raise ValueError(
                    f"cannot read pitch {pitch_input!r}: expected a pitch "
                    f"class, an optional octave and an optional signed cents "
                    f"deviation, e.g. 'C4', 'Bb-1', 'E4-14c', 'F#3+25.5c'"
                )
            pitchclass = match.group('pc')
            if match.group('octave') is not None:
                octave = int(match.group('octave'))
            if match.group('cents') is not None:
                if cents_offset:
                    raise ValueError(
                        f"Pitch({pitch_input!r}, cents_offset={cents_offset!r}): "
                        f"the deviation is given twice; give it in the string "
                        f"or as cents_offset, not both"
                    )
                cents_offset = float(match.group('cents'))

            self._pitchclass = pitchclass
            self._octave = octave
            self._cents_offset = cents_offset
            self._partial = partial
            self._freq = pitchclass_to_freq(pitchclass, octave, cents_offset)
        else:
            if pitch_input is None:
                pitch_input = 'A'
            self._pitchclass = pitch_input
            self._octave = octave
            self._cents_offset = cents_offset
            self._partial = partial
            self._freq = pitchclass_to_freq(pitch_input, octave, cents_offset)
        self._exact = pitchclass_to_freq(self._pitchclass, octave, cents_offset,
                                         hz_round=None)

    @classmethod
    def from_freq(cls, freq: float, partial: Union[int, float, Fraction] = 1):
        """
        Create a Pitch from a frequency in Hertz.

        Parameters
        ----------
        freq : float
            Frequency in Hertz.
        partial : int, float, or Fraction, optional
            Partial number or frequency ratio. Default is 1.

        Returns
        -------
        Pitch
            A new Pitch instance corresponding to the given frequency.
        """
        p = cls(*freq_to_pitchclass(freq), partial=partial)
        p._exact = float(freq)
        return p

    @classmethod
    def _from_exact_freq(cls, freq: float, partial: Union[int, float, Fraction] = 1,
                         exact: float = None):
        """Build a Pitch that carries *freq* EXACTLY.

        The public constructor re-derives the frequency from the symbolic
        name rounded to 4 decimals; collection materialization computes
        exact frequencies (reference x ratio) and must not lose them to
        that round-trip. Symbolic fields (pitchclass/octave/cents) are
        still derived for display.

        ``exact`` is the frequency to compare and transpose by, when *freq*
        was reckoned from a named pitch's rounded one.
        """
        pc, octave, cents = freq_to_pitchclass(freq)
        p = cls.__new__(cls)
        p._pitchclass = pc
        p._octave = octave
        p._cents_offset = cents
        p._partial = partial
        p._freq = freq
        p._exact = float(freq if exact is None else exact)
        return p

    @classmethod
    def from_midi(cls, midi_note: float, partial: Union[int, float, Fraction] = 1):
        """
        Create a Pitch from a MIDI note number.

        Parameters
        ----------
        midi_note : float
            MIDI note number (e.g., 60 for middle C, 69 for A4).
        partial : int, float, or Fraction, optional
            Partial number or frequency ratio. Default is 1.

        Returns
        -------
        Pitch
            A new Pitch instance corresponding to the MIDI note.
        """
        midicents = midi_note * 100
        return cls.from_midicent(midicents, partial)
    
    @classmethod
    def from_midicent(cls, midicent_value: float, partial: Union[int, float, Fraction] = 1):
        """
        Create a Pitch from a MIDI cent value.

        Parameters
        ----------
        midicent_value : float
            MIDI cent value (e.g., 6900 for A4).
        partial : int, float, or Fraction, optional
            Partial number or frequency ratio. Default is 1.

        Returns
        -------
        Pitch
            A new Pitch instance corresponding to the MIDI cent value.
        """
        freq = midicents_to_freq(midicent_value)
        return cls.from_freq(freq, partial)
    
    @property
    def pitchclass(self):
        """str : The pitch class name (e.g., ``'C'``, ``'F#'``)."""
        return self._pitchclass
    
    @property
    def octave(self):
        """int : The octave number."""
        return self._octave
    
    @property
    def cents_offset(self):
        """float : Deviation from equal temperament in cents."""
        return self._cents_offset
    
    @property
    def partial(self):
        """int, float, or Fraction : The partial number or frequency ratio."""
        return self._partial
    
    @property
    def freq(self):
        """float : The frequency in Hertz."""
        return self._freq
    
    @property
    def midicent(self):
        """float : The MIDI cent representation of this pitch."""
        return freq_to_midicents(self.freq)
    
    @property
    def midi(self):
        """float : The MIDI note number, rounded when cents offset is negligible."""
        midi_value = float(self.midicent / 100)
        if abs(self.cents_offset) < 0.01:
            return float(round(midi_value))
        return midi_value
    
    @property
    def virtual_fundamental(self):
        """Pitch : The implied fundamental derived from this pitch's partial number."""
        p = Pitch(*partial_to_fundamental(self.pitchclass, self.octave, self.partial, self.cents_offset))
        p._exact = float(self._exact * -self.partial if self.partial < 0
                         else self._exact / self.partial)
        return p
    
    def _key(self):
        # One key for ==, ordering and hash: equal pitches must hash equal,
        # and only an exact key (not a tolerance) makes == an equivalence
        # relation that a hash can agree with. Partial and spelling do not
        # take part: the same sounding frequency is the same pitch.
        if not self._exact > 0:             # silence, or not a number
            return -math.inf
        return round(1200 * _KEY_STEPS_PER_CENT * math.log2(self._exact / A4_Hz))

    def __eq__(self, other):
        if not isinstance(other, Pitch):
            return NotImplemented
        return self._key() == other._key()
    
    def __lt__(self, other):
        if not isinstance(other, Pitch):
            return NotImplemented
        return self._key() < other._key()
    
    def __le__(self, other):
        if not isinstance(other, Pitch):
            return NotImplemented
        return self._key() <= other._key()
    
    def __gt__(self, other):
        if not isinstance(other, Pitch):
            return NotImplemented
        return self._key() > other._key()
    
    def __ge__(self, other):
        if not isinstance(other, Pitch):
            return NotImplemented
        return self._key() >= other._key()
    
    def __hash__(self):
        return hash(self._key())
    
    def is_same_note(self, other):
        """
        Check whether two pitches share the same pitch class and octave.

        Parameters
        ----------
        other : Pitch
            The pitch to compare against.

        Returns
        -------
        bool
            True if both pitch class and octave match.
        """
        if not isinstance(other, Pitch):
            return False
        return self.pitchclass == other.pitchclass and self.octave == other.octave
    
    def is_same_pitchclass(self, other):
        """
        Check whether two pitches share the same pitch class regardless of octave.

        Parameters
        ----------
        other : Pitch
            The pitch to compare against.

        Returns
        -------
        bool
            True if pitch classes match.
        """
        if not isinstance(other, Pitch):
            return False
        return self.pitchclass == other.pitchclass
    
    def cents_difference(self, other):
        """
        Calculate the interval between this pitch and another in cents.

        Parameters
        ----------
        other : Pitch
            The pitch to measure the interval to.

        Returns
        -------
        float
            Signed interval in cents (positive if self is higher).

        Raises
        ------
        TypeError
            If *other* is not a Pitch instance.
        """
        if not isinstance(other, Pitch):
            raise TypeError("Can only calculate cents difference with another Pitch")
        return 1200 * np.log2(self.freq / other.freq)
    
    def transpose(self, interval) -> 'Pitch':
        """
        Return this pitch transposed by an interval.

        Parameters
        ----------
        interval : Fraction, int, str, Ratio, or Cent
            A frequency ratio (``Fraction``, ``int``, str like ``'3/2'``, or
            the typed unit :func:`~klotho.tonos.types.ratio`) or a cents
            amount via the typed unit :func:`~klotho.tonos.types.cent`.

        Returns
        -------
        Pitch
            A new Pitch at ``freq * factor``, preserving the partial.

        Raises
        ------
        TypeError
            If *interval* is a bare float (or numpy float or ``Decimal``):
            it could be cents or a ratio. Write ``cent(x)`` or ``ratio(x)``.
        ValueError
            If the ratio is zero or negative. For undertones use ``1/n``.

        Notes
        -----
        The frequency is multiplied, not rebuilt from the note name, so
        transpositions that cancel return an equal pitch and a chain of them
        does not drift.

        Examples
        --------
        >>> Pitch('C4').transpose('3/2')
        Pitch(G4 (+1.96¢), 392.44 Hz)

        >>> from klotho.tonos import cent
        >>> Pitch('C4').transpose(cent(-500))
        Pitch(G3, 196.00 Hz)
        """
        kind, value = _transposition_interval(interval)
        if kind == 'cents':
            factor = 2.0 ** (value / 1200.0)
        else:
            factor = float(value)
        return Pitch._from_exact_freq(self._freq * factor, partial=self.partial,
                                      exact=self._exact * factor)

    def equave_shift(self, n: int, equave: Union[int, Fraction, str] = '2/1') -> 'Pitch':
        """
        Return this pitch shifted by *n* equaves (octaves by default).

        Parameters
        ----------
        n : int
            Number of equaves to shift (negative shifts down).
        equave : int, Fraction, or str, optional
            The interval of equivalence. Default is ``'2/1'``.

        Returns
        -------
        Pitch

        Examples
        --------
        >>> Pitch('C4').equave_shift(1)
        Pitch(C5, 523.25 Hz)
        """
        factor = Fraction(equave) ** n
        if not isinstance(factor, Fraction):
            # A float n makes Fraction ** n a float; the unit is still a ratio,
            # so say so rather than trip transpose's bare-float refusal.
            from ..types import ratio
            factor = ratio(factor)
        return self.transpose(factor)

    def at_octave(self, octave: int) -> 'Pitch':
        """
        Return this pitch placed at an absolute octave.

        The pitch class and cents offset are kept; only the octave changes.

        Parameters
        ----------
        octave : int
            The target octave number.

        Returns
        -------
        Pitch

        Examples
        --------
        >>> Pitch('G5').at_octave(3)
        Pitch(G3, 196.00 Hz)
        """
        p = Pitch(self.pitchclass, octave, self.cents_offset, self.partial)
        # The cents offset is rounded for display; the pitch is not.
        p._exact = self._exact * 2.0 ** (octave - self.octave)
        return p

    def with_partial(self, partial: Union[int, float, Fraction]) -> 'Pitch':
        """
        Return a copy of this pitch with a different partial number.

        Parameters
        ----------
        partial : int, float, or Fraction
            The new partial number to assign.

        Returns
        -------
        Pitch
            A new Pitch sharing all attributes except the partial.
        """
        new_pitch = Pitch.__new__(Pitch)
        new_pitch._pitchclass = self._pitchclass
        new_pitch._octave = self._octave
        new_pitch._cents_offset = self._cents_offset
        new_pitch._partial = partial
        new_pitch._freq = self._freq
        new_pitch._exact = self._exact
        return new_pitch
        
    def __repr__(self):
        return self.__str__()
    
    def __str__(self):
        pitch_name = f"{self.pitchclass}{self.octave}"
        
        if abs(self.cents_offset) > 0.01:
            cents_str = f" ({self.cents_offset:+.2f}¢)"
        else:
            cents_str = ""
            
        freq_str = f"{self.freq:.2f} Hz"
        
        return f"Pitch({pitch_name}{cents_str}, {freq_str})" 
