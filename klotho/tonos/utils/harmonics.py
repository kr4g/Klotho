from .frequency_conversion import pitchclass_to_freq, freq_to_pitchclass
from .interval_normalization import _refuse_degenerate_equave
from fractions import Fraction
from typing import Tuple, Union

__all__ = [
    'partial_to_fundamental',
    'first_equave'
]

def partial_to_fundamental(pitchclass: str, octave: int = 4, partial: int = 1, cent_offset: float = 0.0) -> Tuple[str, float]:
    """
    Calculate the fundamental from a pitch and its partial number.

    Given a pitch that represents a specific partial of an unknown
    fundamental, this function back-calculates the fundamental frequency
    and returns its pitch-class information.

    Parameters
    ----------
    pitchclass : str
        Pitch class name (e.g., ``"A"``, ``"C#"``).
    octave : int, optional
        Octave number. Default is 4.
    partial : int, optional
        Partial number (non-zero). Negative values indicate undertones.
        Default is 1.
    cent_offset : float, optional
        Microtonal offset in cents. Default is 0.0.

    Returns
    -------
    namedtuple
        A named tuple with fields ``pitchclass``, ``octave``, and
        ``cents_offset`` for the fundamental.

    Raises
    ------
    ValueError
        If *partial* is zero.
    """
    if partial == 0:
        raise ValueError("Partial number cannot be zero")

    freq = pitchclass_to_freq(pitchclass, octave, cent_offset)
    # For negative partials (undertones), multiply by |p| instead of dividing
    fundamental_freq = freq * abs(partial) if partial < 0 else freq / partial
    return freq_to_pitchclass(fundamental_freq)

def first_equave(harmonic: Union[int, float, Fraction], equave: Union[int, float, Fraction, str] = 2, max_equave: Union[int, float, Fraction, str] = None):
  """
  Return the first equave register in which a harmonic number appears.

  Register ``n`` is the half-open range ``[equave**n, equave**(n+1))``, so an
  exact power of the equave sits at the bottom of its register. With the
  octave: harmonic 1 is in equave 0 (range 1--2), harmonics 2 and 3 first
  appear in equave 1 (range 2--4), harmonics 4 to 7 in equave 2 (range
  4--8), and so on.

  Parameters
  ----------
  harmonic : int, float, or Fraction
      The harmonic number.
  equave : int, float, Fraction, or str, optional
      Interval of equivalence. Default is 2 (octave).
  max_equave : int, float, Fraction, str, or None, optional
      Maximum equave register to search. None means unbounded.

  Returns
  -------
  int or None
      The equave register number, or None if not found within
      *max_equave*.

  Raises
  ------
  ValueError
      If *equave* is 1 or less: such an equave has no registers, and the
      search would never end.
  """
  equave = Fraction(equave)
  if equave <= 1:
    raise _refuse_degenerate_equave("first_equave()", equave)
  max_equave = Fraction(max_equave) if max_equave is not None else None
  n_equave = 0
  while max_equave is None or n_equave <= max_equave:
    if harmonic < equave ** (n_equave + 1):
      return n_equave
    n_equave += 1
  return None
