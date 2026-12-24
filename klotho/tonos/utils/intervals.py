from klotho.utils.algorithms.factors import to_factors
from typing import Union, List, Tuple, Dict, Set, Optional
from collections import namedtuple
import math
import numbers
import sys
from functools import lru_cache
from fractions import Fraction
import numpy as np
from sympy import Rational, root

A4_Hz   = 440.0
A4_MIDI = 69


def _ratio_from(value) -> Fraction:
    """Read an interval ratio as an exact Fraction.

    Exact input (int, Fraction, str such as ``'3/2'``) is taken as written. A
    float's binary expansion does not name the ratio a person meant (``1.1``
    is not exactly ``11/10``), so a float is read as the simplest ratio near
    it whose smaller term is at most 10**6: ``1.1`` reads as ``11/10``,
    ``1.5`` as ``3/2`` and ``0.9`` as ``9/10``. A float below 1 is snapped
    through its inverse, so the bound falls on the smaller term either way
    up: a tiny ratio such as ``1e-7`` reads as ``1/10**7``, never as 0.

    The terms come back as Python ints, so numpy integer input cannot wrap
    around at 2**63 in later arithmetic.
    """
    if isinstance(value, numbers.Real) and not isinstance(value, numbers.Rational):
        x = float(value)
        if not math.isfinite(x):
            raise ValueError(f"an interval ratio must be finite; got {value!r}")
        exact = Fraction(x)
        if exact == 0:
            r = exact
        elif abs(exact) < 1:
            r = 1 / (1 / exact).limit_denominator()
        else:
            r = exact.limit_denominator()
    else:
        r = Fraction(value)
    return Fraction(int(r.numerator), int(r.denominator))

from klotho.utils.data_structures.enums import DirectValueEnumMeta, Enum  

__all__ = [
    'ratio_to_cents',
    'cents_to_ratio',
    'cents_to_setclass',
    'ratio_to_setclass',
    'fold_cents_symmetric',
    'split_partial',
    'harmonic_mean',
    'arithmetic_mean',
    'harmonic_distance',
    'indigestibility',
    'harmonicity',
    'logarithmic_distance',
    'interval_cost',
    'n_tet',
    'ratios_n_tet'
]

def ratio_to_cents(ratio: Union[int, float, Fraction, str], round_to: Optional[int] = None) -> float:
  """
  Convert a musical interval ratio to cents.

  Cents are a logarithmic unit where 1200 cents equals one octave (2/1):
  ``cents = 1200 * log2(ratio)``.

  Parameters
  ----------
  ratio : int, float, Fraction, or str
      The interval ratio (e.g., ``'3/2'``, ``1.5``). It must be positive and
      finite. Exact input (int, Fraction, str) is measured exactly, so a
      ratio too large or too small for a float still has a finite size; a
      float is measured as the real number it is.
  round_to : int, optional
      Decimal places to round the result to. Default is None: no rounding.
      Round for display, not for arithmetic -- rounded sizes no longer add
      up exactly when intervals are stacked.

  Returns
  -------
  float
      The interval size in cents: positive for a rising interval, negative
      for a falling one, 0 for the unison.

  Raises
  ------
  ValueError
      If ``ratio`` is zero, negative, infinite or NaN -- such a ratio has no
      size in cents.

  Examples
  --------
  >>> ratio_to_cents('3/2', round_to=3)
  701.955
  >>> ratio_to_cents(2)
  1200.0
  """
  if isinstance(ratio, numbers.Real) and not isinstance(ratio, numbers.Rational):
    x = float(ratio)
    if not math.isfinite(x) or x <= 0:
      raise ValueError(
        f"ratio_to_cents needs a positive, finite ratio; got {ratio!r}, which has no size in cents"
      )
    cents = 1200.0 * math.log2(x)
  else:
    r = Fraction(ratio)
    if r <= 0:
      raise ValueError(
        f"ratio_to_cents needs a positive ratio; got {ratio!r}, which has no size in cents"
      )
    p, q = r.numerator, r.denominator
    try:
      x = p / q
    except OverflowError:
      x = 0.0
    if math.isfinite(x) and x >= sys.float_info.min:
      cents = 1200.0 * math.log2(x)
    else:
      # Beyond float range: Python's math.log2 is exact-range on ints.
      cents = 1200.0 * (math.log2(p) - math.log2(q))
  if round_to is not None:
    cents = round(cents, round_to)
  return float(cents)

def cents_to_ratio(cents: float) -> str:
  """
  Convert cents to a frequency ratio.

  Parameters
  ----------
  cents : float
      The interval in cents.

  Returns
  -------
  float
      The corresponding frequency ratio.

  Examples
  --------
  >>> cents_to_ratio(1200)
  2.0
  """
  return 2 ** (cents / 1200)

def cents_to_setclass(cent_value: float = 0.0, n_tet: int = 12, round_to: int = 2) -> float:
   """
   Convert a cent value to a pitch-class number in an equal-tempered system.

   Parameters
   ----------
   cent_value : float, optional
       Interval in cents. Default is 0.0.
   n_tet : int, optional
       Number of equal divisions per octave. Default is 12.
   round_to : int, optional
       Decimal places to round to. Default is 2.

   Returns
   -------
   float
       The pitch-class number.
   """
   return round((cent_value / 100)  % n_tet, round_to)

def fold_cents_symmetric(cents: float) -> float:
    """
    Fold a cents value into the range [0, 600].
    
    This implements interval class equivalence, treating intervals
    and their inversions as equivalent. A minor third (~316 cents)
    and a major sixth (~884 cents) both fold to ~316 cents.
    
    The folding works by:
    1. Taking the absolute value
    2. Reducing modulo 1200 (one octave)
    3. If > 600, reflecting: 1200 - value

    Parameters
    ----------
    cents : float
        Cents value to fold.

    Returns
    -------
    float
        Folded cents value in range [0, 600].

    Examples
    --------
    >>> fold_cents_symmetric(316.0)  # minor third
    316.0
    
    >>> fold_cents_symmetric(884.0)  # major sixth (inversion of m3)
    316.0
    
    >>> fold_cents_symmetric(702.0)  # fifth
    498.0
    
    >>> fold_cents_symmetric(-316.0)  # negative minor third
    316.0
    """
    c = abs(cents) % 1200.0
    return c if c <= 600.0 else 1200.0 - c

def ratio_to_setclass(ratio: Union[str, float], n_tet: int = 12, round_to: int = 2) -> float:
  """
  Convert a musical interval ratio to a pitch-class number.

  Parameters
  ----------
  ratio : str or float
      The interval ratio (e.g., ``'3/2'``).
  n_tet : int, optional
      Number of equal divisions per octave. Default is 12.
  round_to : int, optional
      Decimal places to round to. Default is 2.

  Returns
  -------
  float
      The pitch-class number.
  """
  return cents_to_setclass(ratio_to_cents(ratio), n_tet, round_to)

def split_partial(interval:Union[int, float, Fraction, str], n:int = 2):
    """
    Divide an interval into *n* steps of equal *arithmetic* size.

    Returns *n + 1* integers ``[a₀, a₁, …, aₙ]`` in arithmetic progression --
    adjacent members differ by a constant *amount*, not by a constant *ratio*
    -- with ``aₙ / a₀`` equal to the target interval. Read as partials over a
    common fundamental they are harmonic-series pitches, so the subdivision is
    in tune with the harmonic series and not with equal temperament: measured
    in cents the steps shrink as the numbers rise.

    ``split_partial('3/2', 2)`` returns ``[4, 5, 6]``, whose steps are ``5/4``
    (386.31 cents) and ``6/5`` (315.64 cents) -- 70.7 cents apart, more than a
    third of a semitone. Only the additive difference is constant; ``[4, 5, 6]``
    is *not* two equal-tempered steps of half a fifth each.

    "Smallest" is ``k``: the result starts on the lowest ``a₀`` for which the
    progression lands exactly on the target interval. For a target ``p/q`` in
    lowest terms that is ``k = q·n / gcd(p − q, q·n)``, with common difference
    ``(p − q)·k / (q·n)``, so the answer is computed directly and returns at
    once for any ratio.

    Parameters
    ----------
    interval : int, float, Fraction, or str
        The target interval ratio to subdivide. Exact input is taken as
        written. A float is read as the simplest ratio near it whose smaller
        term is at most 10**6: ``1.1`` means ``11/10`` and ``1e-7`` means
        ``1/10**7``, because the float's binary expansion does not name the
        ratio that was meant.
    n : int, optional
        Number of arithmetic steps, at least 1. Default is 2.

    Returns
    -------
    namedtuple
        A named tuple with fields:

        - ``harmonics`` -- list of *n + 1* integers forming the subdivision.
        - ``k`` -- the smallest starting integer that yields a valid result.

    Examples
    --------
    >>> split_partial('3/2', 2)
    result(harmonics=[4, 5, 6], k=4)

    The common difference need not be 1, so the partials are not always
    consecutive:

    >>> split_partial('5/1', 2)
    result(harmonics=[1, 3, 5], k=1)

    Raises
    ------
    TypeError
        If ``n`` is not an integer.
    ValueError
        If ``n`` is less than 1, or a float ``interval`` is infinite or NaN.
    """
    result = namedtuple('result', ['harmonics', 'k'])

    if isinstance(n, bool) or not isinstance(n, numbers.Integral):
        raise TypeError(f"split_partial needs a whole number of steps n; got n={n!r}")
    n = int(n)
    if n < 1:
        raise ValueError(f"split_partial needs at least one step, n >= 1; got n={n}")

    multiplier = _ratio_from(interval)
    p, q = multiplier.numerator, multiplier.denominator
    k = (q * n) // math.gcd(p - q, q * n)
    d = ((p - q) * k) // (q * n)
    harmonics = [k + i * d for i in range(n + 1)]
    return result(harmonics, k)

def harmonic_mean(a: Union[int, float, Fraction, str], b: Union[int, float, Fraction, str]) -> Fraction:
    """
    Calculate the harmonic mean of two values: ``2 / (1/a + 1/b)``.

    In music, the harmonic mean of two intervals produces the
    interval that divides the span *harmonically* (unequal division
    weighted toward the smaller value).

    Parameters
    ----------
    a : int, float, Fraction, or str
        First value.
    b : int, float, Fraction, or str
        Second value.

    Returns
    -------
    Fraction
        The harmonic mean.
    """
    a, b = Fraction(a), Fraction(b)
    return 2 / (1/a + 1/b)

def arithmetic_mean(a: Union[int, float, Fraction, str], b: Union[int, float, Fraction, str]) -> Fraction:
    """
    Calculate the arithmetic mean of two values: ``(a + b) / 2``.

    In music, the arithmetic mean of two intervals produces the
    interval that divides the span *arithmetically* (equal division
    by frequency difference).

    Parameters
    ----------
    a : int, float, Fraction, or str
        First value.
    b : int, float, Fraction, or str
        Second value.

    Returns
    -------
    Fraction
        The arithmetic mean.
    """
    a, b = Fraction(a), Fraction(b)
    return (a + b) / 2

def harmonic_distance(ratio: Union[int, float, Fraction, str]) -> float:
    """
    Compute the Tenney height (harmonic distance) of a ratio.

    For a ratio p/q in lowest terms the Tenney height is defined as
    log2(p * q).  Simpler ratios (small numerator and denominator)
    yield lower values; more complex ratios yield higher values.

    Parameters
    ----------
    ratio : int, float, Fraction, or str
        The ratio to measure.  Strings like ``'3/2'`` are accepted.  Exact
        input is measured exactly, however large its terms.  A float is read
        as the simplest ratio near it whose smaller term is at most 10**6:
        ``1.2`` is measured as ``6/5`` and ``1e-7`` as ``1/10**7``.

    Returns
    -------
    float
        The Tenney height (base-2 logarithm of numerator * denominator).

    Raises
    ------
    ValueError
        If ``ratio`` is zero, or a float ``ratio`` is infinite or NaN.

    Examples
    --------
    >>> harmonic_distance('3/2')
    2.584962500721156

    >>> harmonic_distance('5/4')
    4.321928094887363

    >>> harmonic_distance(Fraction(9, 8))
    6.169925001442312
    """
    r = _ratio_from(ratio)
    if r == 0:
        raise ValueError("harmonic_distance of a zero ratio is undefined")
    p, q = abs(r.numerator), abs(r.denominator)
    # math.log2 takes Python ints of any size; numpy overflows past 2**63.
    return math.log2(p * q)


def indigestibility(n: int) -> float:
    """
    Compute Barlow's indigestibility of a positive integer.

    For ``n = Π pᵢ^aᵢ`` the indigestibility is defined as
    ``ξ(n) = 2 · Σ aᵢ · (pᵢ − 1)² / pᵢ`` (Barlow, *On the Quantification
    of Harmony and Metre*).  Smooth, small-prime numbers digest easily
    (low values); numbers built from large primes do not.

    Parameters
    ----------
    n : int
        A positive integer.  ``indigestibility(1)`` is ``0.0``.

    Returns
    -------
    float
        The indigestibility ξ(n).

    Raises
    ------
    ValueError
        If ``n`` is not a positive integer.  A number with a fractional
        part, such as ``2.9`` or ``'5/2'``, is refused rather than
        truncated; a whole value written another way, such as ``3.0``,
        ``'3'`` or ``'6/2'``, is accepted as ``3``.

    Examples
    --------
    >>> indigestibility(1)
    0.0

    >>> indigestibility(2)
    1.0

    >>> round(indigestibility(3), 4)
    2.6667

    >>> round(indigestibility(5), 4)
    6.4
    """
    # Check before coercing: int(2.9) is 2, a plausible but wrong answer. The
    # route through Fraction matches klotho.utils.algorithms.ratios
    # ._as_whole_number, so '3', '6/2' and Fraction(6, 2) keep working.
    if not isinstance(n, numbers.Integral):
        try:
            try:
                as_fraction = Fraction(n)
            except TypeError:
                if not isinstance(n, numbers.Real):
                    raise
                as_fraction = Fraction(float(n))   # e.g. sympy.Float
        except (TypeError, ValueError, ZeroDivisionError, OverflowError):
            as_fraction = None
        if as_fraction is None or as_fraction.denominator != 1:
            raise ValueError(f"indigestibility requires a positive integer, got {n!r}")
        n = as_fraction.numerator
    n = int(n)
    if n < 1:
        raise ValueError(f"indigestibility requires a positive integer, got {n}")
    return _indigestibility_cached(n)


@lru_cache(maxsize=None)
def _indigestibility_cached(n: int) -> float:
    if n == 1:
        return 0.0
    total = 0.0
    for p, a in to_factors(n).items():
        total += a * (p - 1) ** 2 / p
    return 2.0 * total


def harmonicity(ratio: Union[int, Fraction, str]) -> float:
    """
    Compute Barlow's harmonicity of a ratio.

    For a ratio ``p/q`` in lowest terms the harmonicity is
    ``sgn(ξ(p) − ξ(q)) / (ξ(p) + ξ(q))`` where ξ is
    :func:`indigestibility`.  The magnitude measures how "tuneable" the
    interval is (simpler ratios score higher); the sign carries Barlow's
    polarity — positive when the numerator is the less digestible side
    (otonal, e.g. the fifth ``3/2`` ≈ +0.2727), negative on the utonal
    side (e.g. the fourth ``4/3`` ≈ −0.2143).  When the two sides are
    equally digestible, as in ``256/27`` (ξ is 8 on both), sgn(0) is +1,
    so the interval keeps its magnitude; ``27/256`` has the same value.
    ``harmonicity(1)`` is positive infinity by convention.

    Parameters
    ----------
    ratio : int, Fraction, or str
        The ratio to measure.  Strings like ``'3/2'`` are accepted.
        Exact (rational) input is required; floats are rejected because
        their binary expansion does not name the intended ratio.

    Returns
    -------
    float
        The signed Barlow harmonicity.

    Examples
    --------
    >>> round(abs(harmonicity('3/2')), 4)
    0.2727

    >>> harmonicity(1)
    inf
    """
    if isinstance(ratio, float):
        raise TypeError(
            "harmonicity requires an exact ratio (int, Fraction, or str); "
            "floats are ambiguous"
        )
    r = Fraction(ratio)
    p, q = abs(r.numerator), abs(r.denominator)
    xi_p = _indigestibility_cached(p)
    xi_q = _indigestibility_cached(q)
    denom = xi_p + xi_q
    if denom == 0.0:
        return float('inf')
    # Barlow's sgn is +1 for every value that is not negative, 0 included.
    sign = 1.0 if xi_p >= xi_q else -1.0
    return sign / denom


def logarithmic_distance(a: Union[int, float, Fraction, str], b: Union[int, float, Fraction, str],
                         equave: Union[int, float, Fraction, str] = 2) -> float:
    """
    Calculate the logarithmic distance between two musical intervals.

    Parameters
    ----------
    a : int, float, Fraction, or str
        First interval.
    b : int, float, Fraction, or str
        Second interval.
    equave : int, float, Fraction, or str, optional
        Base for logarithmic scaling. Default is 2 (octave).

    Returns
    -------
    float
        The absolute logarithmic distance.
    """
    match a:
        case int() as i:
            r1 = Fraction(i, 1)
        case Fraction() as f:
            r1 = f
        case str() as s:
            r1 = Fraction(s)
        case _:
            raise TypeError("Unsupported type")

    match b:
        case int() as i:
            r2 = Fraction(i, 1)
        case Fraction() as f:
            r2 = f
        case str() as s:
            r2 = Fraction(s)
        case _:
            raise TypeError("Unsupported type")
            
    dist_interval = r2 / r1
    return abs(np.log(float(dist_interval)) / np.log(float(equave)))

def interval_cost(a: Union[int, float, Fraction, str], b: Union[int, float, Fraction, str], diff_coeff: float = 1.0, prime_coeff: float = 1.0,
                  equave: Union[int, float, Fraction, str] = 2) -> float:
    """
    Compute a weighted cost of moving between two intervals.

    Combines logarithmic distance with prime-factorization distance.

    Parameters
    ----------
    a : int, float, Fraction, or str
        First interval.
    b : int, float, Fraction, or str
        Second interval.
    diff_coeff : float, optional
        Weight for logarithmic distance. Default is 1.0.
    prime_coeff : float, optional
        Weight for prime-exponent difference. Default is 1.0.
    equave : int, float, Fraction, or str, optional
        Base for logarithmic scaling. Default is 2.

    Returns
    -------
    float
        The weighted cost.
    """
    match a:
        case int() as i:
            r1 = Fraction(i, 1)
        case Fraction() as f:
            r1 = f
        case str() as s:
            r1 = Fraction(s)
        case _:
            raise TypeError("Unsupported type")

    match b:
        case int() as i:
            r2 = Fraction(i, 1)
        case Fraction() as f:
            r2 = f
        case str() as s:
            r2 = Fraction(s)
        case _:
            raise TypeError("Unsupported type")

    log_dist = logarithmic_distance(r1, r2, equave)

    f1 = to_factors(r1)
    f2 = to_factors(r2)
    p_all = set(f1.keys()) | set(f2.keys())
    prime_diff = sum(abs(f1.get(p, 0) - f2.get(p, 0)) for p in p_all)

    return diff_coeff * log_dist + prime_coeff * prime_diff

def n_tet(divisions: int = 12, equave: Union[int, float, Fraction, str] = 2, nth_division: int = 1, symbolic: bool = False) -> Union[float, Rational]:
    """
    Calculate the frequency ratio of the *nth* step in an equal temperament.

    Parameters
    ----------
    divisions : int, optional
        Number of equal divisions of the equave. Default is 12.
    equave : int, float, Fraction, or str, optional
        The interval to divide. Default is 2 (octave).
    nth_division : int, optional
        Which step to compute. Default is 1.
    symbolic : bool, optional
        If True, return a sympy expression instead of a float.
        Default is False.

    Returns
    -------
    float or sympy.Rational
        The frequency ratio.
    """
    ratio = root(Fraction(equave), Rational(divisions)) ** nth_division
    return ratio if symbolic else float(ratio)

def ratios_n_tet(divisions: int = 12, equave: Union[int, float, Fraction, str] = 2, symbolic: bool = False) -> List[Union[float, Rational]]:
  """
  Return all step ratios for an equal temperament.

  Parameters
  ----------
  divisions : int, optional
      Number of equal divisions. Default is 12.
  equave : int, float, Fraction, or str, optional
      The interval to divide. Default is 2 (octave).
  symbolic : bool, optional
      If True, return sympy expressions. Default is False.

  Returns
  -------
  list of float or sympy.Rational
      Frequency ratios for steps 0 through ``divisions - 1``.

  References
  ----------
  https://en.wikipedia.org/wiki/Equal_temperament
  """
  return [n_tet(divisions, equave, nth_division, symbolic) for nth_division in range(divisions)]
