from klotho.utils.algorithms.factors import to_factors
import math
import numbers
from typing import Union, List, Tuple, Dict, Set
from fractions import Fraction

A4_Hz   = 440.0
A4_MIDI = 69

from klotho.utils.data_structures.enums import DirectValueEnumMeta, Enum  

__all__ = [
    'equave_reduce',
    'reduce_interval',
    'reduce_interval_relative',
    'reduce_sequence_relative',
    'fold_interval',
    'reduce_freq'
]


def _refuse_non_positive(where: str, arg: str, value) -> ValueError:
  """Build the refusal for a value that no amount of reduction can move."""
  return ValueError(
      f"{where} cannot reduce {arg}={value!r}. Reduction multiplies by the "
      f"equave until the value reaches the bottom of the range, and no number "
      f"of multiplications carries zero or a negative number there -- the loop "
      f"would never end, and the process would hang with no exception and no "
      f"output. Ratios and frequencies are positive by definition; a 0 here is "
      f"usually an empty product, or a division that collapsed further "
      f"upstream. Correct the value where it is produced, or drop it before "
      f"reducing it."
  )


def _refuse_degree_not_a_ratio(where: str, degree) -> ValueError:
  """Build the refusal for a degree that cannot be a ratio, only cents."""
  return ValueError(
      f"{where} cannot use degree {degree} in interval_type='ratios' (the "
      f"default): a frequency ratio is a finite number above 0, and no number "
      f"of equaves brings {degree} into range. If these degrees are cents, pass "
      f"interval_type='cents'; if they are ratios, the unison is 1 and an "
      f"interval below it is a fraction such as '2/3'."
  )


def _refuse_degenerate_equave(where: str, equave) -> ValueError:
  """Build the refusal for an equave that cannot walk a value into range."""
  return ValueError(
      f"{where} cannot reduce by equave={equave!r}. An interval of equivalence "
      f"must be greater than 1: reduction walks the value into range by "
      f"multiplying or dividing by the equave, and an equave of 1 never moves "
      f"it, while an equave of 0 or less never moves it consistently upward -- "
      f"the loop would never end, and the process would hang with no exception "
      f"and no output. Use 2 for the octave, 3 for the Bohlen-Pierce tritave, "
      f"or any ratio above 1."
  )


# --- Cost guards on an equave reduction ---------------------------------
#
# ``_refuse_degenerate_equave`` above catches an equave of 1 or less, which
# never terminates at all. An equave a hair ABOVE 1 does terminate, in
# principle, and is useless in practice: reduction walks a degree into range
# one equave at a time, so the number of steps is (size of the degree)
# divided by (size of the equave).
#
# Two different things go wrong as that step count grows.
#
#   TIME. Each step is one arithmetic operation, so a million steps is a
#   visible pause and a billion is a frozen interpreter with no exception and
#   no output -- the same symptom the degenerate guard exists to prevent.
#
#   SIZE. In ratio mode the arithmetic is exact, so each division multiplies
#   the numerator and the denominator by the equave's own numerator and
#   denominator: the result grows by roughly one equave's worth of BITS per
#   step. Measured 2026-09-01: reducing 3/2 by 761963/761523 (one cent, a
#   20-bit numerator) takes 701 steps and lands on a Fraction whose numerator
#   is 13,699 bits -- 4,124 decimal digits. CPython refuses to render an
#   integer longer than ``sys.get_int_max_str_digits()`` (4300 digits by
#   default), so such an object is CONSTRUCTED successfully and then cannot
#   be printed: ``repr()`` raises "Exceeds the limit (4300 digits) for integer
#   string conversion". That is worse than a hang, because nothing looks wrong
#   until someone prints the scale.
#
# The size limit binds long before the time limit, so both are checked, and
# both are checked BEFORE any reduction runs. 14,000 bits is about 4,214
# decimal digits, which stays under CPython's 4,300-digit default with margin
# for the estimate being approximate (measured within 10% across two decades
# of equave sizes).
MAX_REDUCTION_STEPS = 100_000
MAX_REDUCTION_BITS = 14_000


def _size_in_cents(value) -> float:
  """Size of a positive ratio in cents, without ever calling ``float()`` on it.

  A Fraction produced by reduction can be far too large to survive
  ``float()``, so the logarithm is taken on the numerator and the denominator
  separately. Returns 0.0 for anything that is not a positive ratio; the
  zero/negative cases are refused by ``_refuse_non_positive`` at the point
  where they would actually spin.
  """
  if isinstance(value, Fraction):
    if value.numerator <= 0:
      return 0.0
    return 1200.0 * (math.log2(value.numerator) - math.log2(value.denominator))
  try:
    value = float(value)
  except (TypeError, ValueError, OverflowError):
    return 0.0
  if not (value > 0.0) or not math.isfinite(value):
    return 0.0
  return 1200.0 * math.log2(value)


def _refuse_costly_reduction(where: str, equave, steps: int, bits) -> ValueError:
  """Build the refusal for an equave so close to the unison that reducing by
  it would appear to hang, or would build a number too large to print."""
  detail = (
      f"about {steps:,} divisions per degree"
      if bits is None else
      f"about {steps:,} divisions per degree, ending on a number of roughly "
      f"{bits:,} bits ({int(bits * 0.30103):,} decimal digits)"
  )
  return ValueError(
      f"{where} cannot reduce by equave={equave!r}: it is too close to the "
      f"unison. Reduction walks each degree into range one equave at a time, "
      f"and this equave needs {detail}. Past that point the call stops "
      f"responding with no exception and no output, and in ratio mode the "
      f"result can exceed CPython's 4300-digit limit on printing an integer, "
      f"so the object is built and then raises when anyone prints it. Note "
      f"which reading applies: in ratios mode EVERY spelling of the equave is "
      f"a ratio -- 2, 2.0, Fraction(2, 1) and '2/1' are all the octave -- "
      f"while in cents mode the equave is a cents value, so 1200.0 is the "
      f"octave and 1901.955 the Bohlen-Pierce tritave."
  )


def _refuse_collapsed_float_equave(where: str, equave, max_denominator: int) -> ValueError:
  """Build the refusal for a float equave above 1 that is so near to 1 that
  its nearest ratio with a denominator of *max_denominator* or less is 1."""
  return ValueError(
      f"{where} cannot reduce by equave={equave!r}: it is above 1 but too "
      f"close to the unison. A decimal equave is read as the nearest ratio "
      f"with a denominator of at most {max_denominator:,}, and here that is "
      f"1/1, which moves nothing. Use a wider equave. In "
      f"interval_type='ratios' the octave is 2; if the equave is a size in "
      f"cents, pass interval_type='cents', where the octave is 1200.0."
  )


def _refuse_ratio_equave_in_cents_mode(where: str, equave) -> ValueError:
  """Build the refusal for a ratio written where cents are meant.

  A fraction -- a ``Fraction`` instance, or a string in fraction format like
  ``'3/1'`` -- is unambiguously a ratio everywhere else in Klotho. Written in
  a field that means cents it is a category error, not an ambiguity, so it is
  refused rather than guessed at in either direction.
  """
  try:
    as_ratio = Fraction(equave)
    ratio_cents = 1200.0 * (math.log2(as_ratio.numerator)
                            - math.log2(as_ratio.denominator))
    ratio_reading = (f"the interval {as_ratio.numerator}/{as_ratio.denominator}"
                     f", which is {ratio_cents:.4f} cents")
    ratio_fix = f"pass equave={ratio_cents:.4f}"
  except (ValueError, ZeroDivisionError, TypeError):
    ratio_reading = "an interval ratio"
    ratio_fix = "pass its size in cents"
  return ValueError(
      f"{where} was given interval_type='cents' with equave={equave!r}, which "
      f"is written as a RATIO. In cents mode the equave is a CENTS value, so "
      f"the two readings disagree and neither is guessed. Both readings, and "
      f"how to spell each: (1) you meant {ratio_reading} -- {ratio_fix}, or "
      f"keep equave={equave!r} and use interval_type='ratios'; (2) you meant "
      f"that many cents -- write it as a plain number, e.g. equave=1200.0 for "
      f"the octave or equave=1901.955 for the Bohlen-Pierce tritave. In "
      f"ratios mode no such refusal applies: 2, 2.0, Fraction(2, 1) and '2/1' "
      f"are all the octave."
  )


def check_reduction_cost(where: str, equave, degrees, interval_type: str = 'ratios') -> None:
  """Refuse an unaffordable equave reduction before any of it runs.

  Parameters
  ----------
  where : str
      Name of the caller, used in the refusal message.
  equave : Fraction or float
      The equave already resolved to the form *interval_type* works in: a
      ``Fraction`` ratio for ``"ratios"``, a cents ``float`` for ``"cents"``.
  degrees : iterable
      The converted degrees, in the same units as *equave*. In ratios mode
      one float among them makes the caller reduce them all in float
      arithmetic, where a number never grows: only the step count is bounded
      then, not the size of an exact result.
  interval_type : str, optional
      ``"ratios"`` or ``"cents"``. Default ``"ratios"``.
  """
  degrees = [d for d in degrees]
  if not degrees:
    return

  if interval_type == 'cents':
    equave_cents = float(equave)
    if not (equave_cents > 0.0) or not math.isfinite(equave_cents):
      raise _refuse_degenerate_equave(where, equave)
    widest = max((abs(float(d)) for d in degrees), default=0.0)
    steps = int(widest / equave_cents)
    if steps > MAX_REDUCTION_STEPS:
      raise _refuse_costly_reduction(where, equave, steps, None)
    return

  equave = Fraction(equave)
  if equave <= 1:
    raise _refuse_degenerate_equave(where, equave)
  equave_cents = 1200.0 * (math.log2(equave.numerator)
                           - math.log2(equave.denominator))
  # Bits added per division: measured against actual reductions across
  # equaves from 1 to 20 cents and denominators from 10**3 to 2**52, the
  # result's bit length came to 0.90-1.00 times this estimate.
  equave_bits = max(equave.numerator.bit_length(),
                    equave.denominator.bit_length())
  widest = max((abs(_size_in_cents(d)) for d in degrees), default=0.0)
  if equave_cents <= 0.0:
    # An exact Fraction strictly greater than 1 whose numerator and
    # denominator are within one float ulp of each other in log2 -- e.g.
    # Fraction(2**53 + 1, 2**53) -- measures as exactly 0.0 cents wide.
    # The equave is real, so the `equave <= 1` guard above does not fire,
    # but no finite number of divisions by it reduces anything, and
    # dividing by that width to price the work raises ZeroDivisionError
    # rather than the ValueError this function exists to produce.
    raise _refuse_costly_reduction(where, equave, MAX_REDUCTION_STEPS + 1, None)
  steps = int(widest / equave_cents)
  if any(isinstance(d, float) for d in degrees):
    if steps > MAX_REDUCTION_STEPS:
      raise _refuse_costly_reduction(where, equave, steps, None)
    return
  if steps > MAX_REDUCTION_STEPS:
    raise _refuse_costly_reduction(where, equave, steps, steps * equave_bits)
  if steps * equave_bits > MAX_REDUCTION_BITS:
    raise _refuse_costly_reduction(where, equave, steps, steps * equave_bits)


# --- Exact reduction in the bare helpers --------------------------------
#
# ``equave_reduce`` and ``reduce_interval`` are public and are reached
# without ``check_reduction_cost`` in front of them, so they cannot rely on
# it. They also cannot walk one equave at a time: with an equave a hair above
# the unison the walk is hundreds of thousands of exact divisions over ever
# larger Fractions (docket OPS-29 measured equave_reduce(3/2, 1000001/1000000)
# with no result after 120 s). Instead they count the steps k directly -- a
# logarithm gives an estimate, and exact Fraction comparisons correct it --
# and build the answer from one power ``equave**k``. The result is exactly
# the one the step-by-step walk would reach.
#
# That power has roughly k times the equave's bit length. Building it and
# normalising the product costs about 0.05-0.14 s at 1,000,000 bits (measured
# 2026-12-04 for equaves 3/2, 32805/32768 and 1000001/1000000), and the cost
# grows faster than linearly past that, so a walk whose power would exceed
# this many bits is refused with a ValueError rather than attempted. The
# ceiling is far above what ``check_reduction_cost`` admits for Scale and
# Chord (MAX_REDUCTION_BITS), so nothing those accept is refused here.
MAX_EXACT_REDUCTION_BITS = 1_000_000


def _exact(value) -> Fraction:
  """The exact value of *value* as a Fraction with plain ``int`` parts.

  Every interval, equave and finite bound the reducers compute with exactly
  passes through here, so it accepts every real type a caller can hand them:

  - ``Fraction(numpy.int64(3))`` keeps numpy integers as its numerator and
    denominator; they overflow silently past 64 bits and lack
    ``bit_length``, so the parts are made plain ints.
  - ``Fraction()`` refuses numpy float16, float32 and longdouble, which are
    real numbers but not ``float`` subclasses. Their ``as_integer_ratio()``
    is exact, so the value is the same one a comparison with them uses.
  """
  try:
    f = Fraction(value)
  except TypeError:
    if not (isinstance(value, numbers.Real)
            and hasattr(value, 'as_integer_ratio')):
      raise
    p, q = value.as_integer_ratio()
    return Fraction(int(p), int(q))
  if type(f.numerator) is int and type(f.denominator) is int:
    return f
  return Fraction(int(f.numerator), int(f.denominator))


def _plain_count(n_equaves):
  """An integral *n_equaves* (a numpy integer included) as a plain ``int``.

  A numpy count made ``equave**n_equaves`` an overflowing int64. Other
  numbers (a float window, say) pass through unchanged.
  """
  if isinstance(n_equaves, numbers.Integral) and type(n_equaves) is not int:
    return int(n_equaves)
  return n_equaves


def _describe_ratio(value: Fraction) -> str:
  """A ratio as ``p/q``, or by its size when the digits would not fit a message."""
  p, q = value.numerator, value.denominator
  if max(p.bit_length(), q.bit_length()) <= 256:
    return f"{p}" if q == 1 else f"{p}/{q}"
  return (f"a ratio of {max(p.bit_length(), q.bit_length()):,} bits "
          f"({_size_in_cents(value):.6f} cents)")


def _log_abs_ln(value: Fraction) -> float:
  """``log(|ln(value)|)`` for a positive Fraction, finite where ``ln(value)``
  itself is below the smallest float.

  An equave such as ``(2**1100 + 1) / 2**1100`` has a natural log near
  ``2**-1100``, which a float rounds to 0.0; dividing by it gave an infinite
  step count and refused a walk of one step. Working one log level up keeps
  such a value representable. Returns ``-inf`` for exactly 1.
  """
  p, q = value.numerator, value.denominator
  if p == q:
    return -math.inf
  if q <= 2 * p and p <= 2 * q:
    d = p - q
    r = d / q  # int / int true division is correctly rounded
    if abs(r) >= 1e-300:  # a normal float, far above the subnormal range
      return math.log(abs(math.log1p(r)))
    # ln(1 + r) = r * (1 - r/2 + ...): for |r| < 1e-300 the correction is
    # far below a float's resolution, so |ln(value)| = |d| / q.
    return math.log(abs(d)) - math.log(q)
  return math.log(abs(math.log(p) - math.log(q)))


def _refuse_unaffordable_walk(where: str, interval: Fraction, equave: Fraction,
                              steps, equave_bits: int,
                              label: str = 'interval') -> ValueError:
  """Build the refusal for a walk whose exact power is too large to build."""
  if steps is None:
    size = "more than 10**308 equave steps, more than a float can count"
  else:
    power_bits = steps * equave_bits
    # Integer arithmetic: power_bits can be far beyond float range.
    size = (f"about {steps:,} equave steps, so the power equave**{steps:,} "
            f"it must build has roughly {power_bits:,} bits "
            f"({power_bits * 30103 // 100000:,} decimal digits)")
  return ValueError(
      f"{where} cannot reduce {label}={_describe_ratio(interval)} by "
      f"equave={_describe_ratio(equave)}: the equave is too narrow for a "
      f"value this far from the target range. Reducing it takes {size}, past "
      f"the {MAX_EXACT_REDUCTION_BITS:,}-bit ceiling on an exact reduction; "
      f"beyond it the call can stop responding for minutes or longer, and an "
      f"exact result built from such a power is usually too large to print "
      f"(CPython refuses to render an integer of more than 4300 digits). Use "
      f"a wider equave, or a smaller "
      f"interval, or work in cents with floats where an exact ratio is not "
      f"needed."
  )


def _power_walk(where: str, original: Fraction, x: Fraction, equave: Fraction,
                bound: Fraction, upward: bool, label: str = 'interval',
                strict: bool = False) -> Fraction:
  """What one loop of the step-by-step walk returns, from a counted power.

  ``upward`` (requires ``x < bound``): the value of
  ``while x < bound: x *= equave``, i.e. ``x * equave**k`` for the smallest
  ``k >= 1`` with ``x * equave**k >= bound``.

  downward (requires ``x >= bound``): the value of
  ``while x >= bound: x /= equave``, i.e. ``x / equave**k`` for the smallest
  ``k >= 1`` with ``x / equave**k < bound``. With ``strict`` (requires
  ``x > bound``) the loop is ``while x > bound``, and the result is the first
  ``x / equave**k <= bound``.
  """
  def beyond(v):
    return v > bound if strict else v >= bound

  equave_bits = max(equave.numerator.bit_length(),
                    equave.denominator.bit_length())
  # The step count is gap / ln(equave) with gap = |ln(x / bound)|, taken one
  # log level up so that an equave whose ln is below the smallest float still
  # gives a finite count (see _log_abs_ln).
  try:
    estimate = math.exp(_log_abs_ln(x / bound) - _log_abs_ln(equave))
  except OverflowError:
    estimate = math.inf
  if not math.isfinite(estimate):
    raise _refuse_unaffordable_walk(where, original, equave, None, equave_bits,
                                    label)
  # Upward needs x*e^k >= bound, i.e. k >= gap/ln(e); downward needs
  # x/e^k < bound, i.e. k > gap/ln(e) (strict: x/e^k <= bound, k >= gap/ln(e)).
  # The logs carry a relative error near 1e-13 at most, so the estimate is off
  # by at most a step for any count under the ceiling, which the exact
  # correction below repairs.
  k = max(1, math.ceil(estimate) if upward or strict
          else math.floor(estimate) + 1)
  # One step costs what one step of the old loop cost, so it is never refused.
  if k > 1 and k * equave_bits > MAX_EXACT_REDUCTION_BITS:
    raise _refuse_unaffordable_walk(where, original, equave, k, equave_bits,
                                    label)
  power = equave ** k
  if upward:
    y = x * power
    while y < bound:
      y *= equave
      k += 1
    while k > 1 and y / equave >= bound:
      y /= equave
      k -= 1
  else:
    y = x / power
    while beyond(y):
      y /= equave
      k += 1
    while k > 1 and not beyond(y * equave):
      y *= equave
      k -= 1
  return y


def _walk_by_equave(where: str, interval: Fraction, equave: Fraction,
                    lower: Fraction, upper: Fraction) -> Fraction:
  """Exactly ``while x < lower: x *= equave`` then ``while x >= upper: x /= equave``,
  computed from a counted number of steps instead of one step at a time.
  *interval* must be positive and *equave* greater than 1."""
  original = x = interval
  # A non-integer n_equaves makes the bound a float (a numpy float, for a
  # numpy count); its exact value is the one a comparison with it uses, so
  # converting it changes no result. An infinite or NaN bound (from an
  # infinite or NaN count) stays a float and is compared as the old loop
  # compared it: x >= inf and any comparison with NaN are False, so no walk
  # starts against it.
  lower, upper = _comparable_bound(lower), _comparable_bound(upper)
  if x < lower:
    if not isinstance(lower, Fraction):
      raise _refuse_unreachable_bound(where, 'lower', lower)
    x = _power_walk(where, original, x, equave, lower, upward=True)
  if x >= upper:
    if not isinstance(upper, Fraction):
      raise _refuse_unreachable_bound(where, 'upper', upper)
    x = _power_walk(where, original, x, equave, upper, upward=False)
  return x


def _refuse_unreachable_bound(where: str, side: str, bound) -> ValueError:
  """Build the refusal for a window bound that no number of steps reaches.

  Only an infinite lower bound (or a negative infinite upper one) gets here;
  the old step-by-step loop never ended on either.
  """
  return ValueError(
      f"{where} cannot fold into a window whose {side} bound is {bound!r}: "
      f"no finite number of equave steps reaches it. Check n_equaves."
  )


def _refuse_n_equaves(where: str, n_equaves) -> ValueError:
  """Build the refusal for a reduction window narrower than one equave."""
  return ValueError(
      f"{where} needs n_equaves >= 1, got n_equaves={n_equaves!r}. The "
      f"result lies in [1, equave**n_equaves). For 0 < n_equaves < 1 that "
      f"window is narrower than one equave, so some intervals have no "
      f"transposition inside it (with equave 3 and n_equaves=0.5 the window "
      f"is [1, 1.732), and 2 has none: 2/3 is below it, 2 above). For "
      f"n_equaves=0 the window is [1, 1), which holds no value at all; a "
      f"negative count runs it backwards; a NaN count names no window. Use "
      f"n_equaves=1 to reduce into a single equave."
  )


def equave_reduce(interval:Union[int, float, Fraction, str], equave:Union[Fraction, int, str, float] = 2, n_equaves:int = 1) -> Union[int, float, Fraction]:
  """
  Reduce an interval into the range ``[1, equave^n_equaves)``.

  The result is the value reached by multiplying by *equave* while the
  interval is below 1, then dividing by it while the interval is at or
  above ``equave^n_equaves``. An interval already in range is returned
  unchanged. The number of steps is counted directly and applied as one
  power of the equave, so the cost grows with the size of that power
  (about the number of steps times the bits in the equave) rather than
  with one division per step. A walk whose power would pass
  ``MAX_EXACT_REDUCTION_BITS`` bits is refused (see Raises).

  Parameters
  ----------
  interval : int, float, Fraction, or str
      The interval to reduce.
  equave : Fraction, int, str, or float, optional
      Interval of equivalence. Default is 2 (octave).
  n_equaves : int, optional
      Number of equaves for the reduction window, at least 1. Default is 1.
      A non-integer count of at least 1 is accepted for a non-octave
      equave.

  Returns
  -------
  Fraction
      The equave-reduced interval.

  Raises
  ------
  ValueError
      If *interval* is zero or negative, or if *equave* is 1 or less:
      no number of steps would bring either into range. If *n_equaves* is
      less than 1 or NaN: the window ``[1, equave^n_equaves)`` is then
      narrower than one equave, so some intervals have no transposition in
      it (equave 3, n_equaves 0.5: the window is ``[1, 1.732)`` and 2 has
      none), and for ``n_equaves <= 0`` it is empty or runs backwards. If
      *equave* is so close to the unison that the exact
      reduction would need a power of the equave larger than
      ``MAX_EXACT_REDUCTION_BITS`` bits.
  """
  interval = _exact(interval)
  equave = _exact(equave)
  n_equaves = _plain_count(n_equaves)
  if interval <= 0:
    raise _refuse_non_positive('equave_reduce()', 'interval', interval)
  if equave <= 1:
    raise _refuse_degenerate_equave('equave_reduce()', equave)
  # Written as ``not >=`` so that a NaN count, for which every comparison is
  # False, is refused here too rather than slipping through.
  if not (n_equaves >= 1):
    raise _refuse_n_equaves('equave_reduce()', n_equaves)
  if equave == 2:
    # The guard above already established interval > 0, which this fast path
    # requires; it used to test that itself and fall through into the
    # unguarded slow loop, which is where the hang lived.
    # octave fast path: the multiply/divide loops are single bit-shifts.
    # Semantics preserved exactly: <1 multiplies until first >=1 (lands
    # in [1/2..1)*2 = [1,2)); >=2^n divides until first <2^n (lands in
    # [2^(n-1), 2^n)); in-range inputs pass through untouched.
    p, q = interval.numerator, interval.denominator
    if p < q:
      k = q.bit_length() - p.bit_length()
      if (p << k) < q:
        k += 1
      return Fraction(p << k, q)
    if p >= (q << n_equaves):
      m = max(1, p.bit_length() - q.bit_length() - n_equaves)
      while p >= (q << (n_equaves + m)):
        m += 1
      return Fraction(p, q << m)
    return interval
  return _walk_by_equave('equave_reduce()', interval, equave,
                         Fraction(1), equave**n_equaves)

def reduce_interval(interval:Union[Fraction, int, float, str], equave:Union[Fraction, int, float, str] = 2, n_equaves:int = 1) -> Fraction: 
  """
  Fold an interval into the bipolar range ``[1/equave^n, equave^n)``.

  Unlike ``equave_reduce``, the lower bound extends below unison,
  allowing sub-fundamental intervals to be represented.

  Parameters
  ----------
  interval : Fraction, int, float, or str
      The interval to fold.
  equave : Fraction, int, float, or str, optional
      Interval of equivalence. Default is 2.
  n_equaves : int, optional
      Number of equaves for the range. Default is 1.

  Returns
  -------
  Fraction
      The folded interval.

  Raises
  ------
  ValueError
      If *interval* is zero or negative, or if *equave* is 1 or less.
      Either case would spin the folding loop forever. Also if *equave* is
      so close to the unison that the exact fold would need a power of the
      equave larger than ``MAX_EXACT_REDUCTION_BITS`` bits.
  """
  interval = _exact(interval)
  equave = _exact(equave)
  n_equaves = _plain_count(n_equaves)
  if interval <= 0:
    raise _refuse_non_positive('reduce_interval()', 'interval', interval)
  if equave <= 1:
    raise _refuse_degenerate_equave('reduce_interval()', equave)
  # Same stopping rule as the old one-step-at-a-time loops, with the steps
  # counted directly (see _walk_by_equave).
  return _walk_by_equave('reduce_interval()', interval, equave,
                         1/(equave**n_equaves), equave**n_equaves)

def reduce_interval_relative(target: Union[Fraction, int, float, str], source: Union[Fraction, int, float, str], equave: Union[Fraction, int, float, str] = 2) -> Fraction:
    """
    Fold *target* to the equave transposition closest to *source*.

    *target* and *source* are first raised by whole equaves to at least 1.
    The result is the transposition ``target * equave**j`` with the least
    absolute distance ``|source - target * equave**j|``; on a tie, the one
    nearer to *target* in equave steps. The number of steps is counted
    directly rather than walked one equave at a time.

    Parameters
    ----------
    target : Fraction, int, float, or str
        The interval to fold.
    source : Fraction, int, float, or str
        The reference interval.
    equave : Fraction, int, float, or str, optional
        Interval of equivalence. Default is 2.

    Returns
    -------
    Fraction
        The transposition of *target* that minimizes ``|source - target|``.

    Raises
    ------
    ValueError
        If *target* or *source* is zero or negative, or if *equave* is 1 or
        less. Any of these would spin the transposition loop forever. Also if
        *equave* is so close to the unison that the exact fold would need a
        power of the equave larger than ``MAX_EXACT_REDUCTION_BITS`` bits.
    """
    target = _exact(target)
    source = _exact(source)
    equave = _exact(equave)

    if target <= 0:
        raise _refuse_non_positive('reduce_interval_relative()', 'target', target)
    if source <= 0:
        raise _refuse_non_positive('reduce_interval_relative()', 'source', source)
    if equave <= 1:
        raise _refuse_degenerate_equave('reduce_interval_relative()', equave)

    where = 'reduce_interval_relative()'
    original = target
    if target < 1:
        target = _power_walk(where, original, target, equave, Fraction(1),
                             upward=True, label='target')
    if source < 1:
        source = _power_walk(where, source, source, equave, Fraction(1),
                             upward=True, label='source')

    # The old search probed one equave up and one down per round and kept a
    # probe only when it was strictly closer. |source - target * equave**j|
    # falls and then rises in j, so only one direction can improve, and the
    # search stops at whichever of the two transpositions bracketing source,
    # lo <= source < hi = lo * equave, is strictly closer -- on a tie, the one
    # it reached first. Counting the steps to the bracket gives the same pick.
    if source == target:
        return target
    if source > target:
        # Upward: hi = target * equave**k, the first transposition >= source.
        hi = _power_walk(where, original, target, equave, source,
                         upward=True, label='target')
        if hi == source:
            return hi
        lo = hi / equave
        return hi if hi - source < source - lo else lo
    # Downward: lo = target / equave**k, the first transposition < source.
    lo = _power_walk(where, original, target, equave, source,
                     upward=False, label='target')
    hi = lo * equave
    if hi == source:
        return hi
    return lo if source - lo < hi - source else hi

def reduce_sequence_relative(sequence: List[Union[Fraction, int, float, str]], equave: Union[Fraction, int, float, str] = 2) -> List[Fraction]:
    """
    Fold a sequence of intervals to minimise octave jumps between neighbours.

    The first and last intervals are kept as anchors. Interior intervals are
    folded forward then backward to minimise adjacent displacement.

    Parameters
    ----------
    sequence : list of Fraction, int, float, or str
        Intervals to fold.
    equave : Fraction, int, float, or str, optional
        Interval of equivalence. Default is 2.

    Returns
    -------
    list of Fraction
        Folded intervals preserving the original start and end values.
    """
    if len(sequence) <= 2:
        return [Fraction(x) for x in sequence]
    
    result = [Fraction(x) for x in sequence]
    
    for i in range(1, len(sequence)-1):
        result[i] = reduce_interval_relative(result[i], result[i-1], equave)
    
    for i in range(len(sequence)-2, 0, -1):
        result[i] = reduce_interval_relative(result[i], result[i+1], equave)
    
    return result
  
def fold_interval(interval: Union[Fraction, int, float, str], lower_thresh: Union[Fraction, int, float, str], upper_thresh: Union[Fraction, int, float, str]) -> Fraction:
    """
    Reflect an interval back and forth between two bounds until it lies inside.

    An interval above the upper bound is reflected down by the interval it
    overshoots; one below the lower bound is reflected up. The reflection is
    repeated while the result is still outside, so the answer always lies in
    ``[lower_thresh, upper_thresh]``. An interval already inside is returned
    unchanged. The reflections are counted rather than walked, and exact.

    Parameters
    ----------
    interval : Fraction, int, float, or str
        The interval to fold, above 0.
    lower_thresh : Fraction, int, float, or str
        Lower boundary, above 0.
    upper_thresh : Fraction, int, float, or str
        Upper boundary, above *lower_thresh*.

    Returns
    -------
    Fraction
        The folded interval.

    Raises
    ------
    ValueError
        If *interval* or *lower_thresh* is zero or negative, if
        *upper_thresh* is not above *lower_thresh*, or if the window is so
        narrow and the interval so far away that the exact fold would need a
        number of more than ``MAX_EXACT_REDUCTION_BITS`` bits.

    Examples
    --------
    >>> fold_interval('5/2', 1, 2)
    Fraction(8, 5)

    >>> fold_interval(5, 1, 2)
    Fraction(5, 4)
    """
    interval = _exact(interval)
    lower = _exact(lower_thresh)
    upper = _exact(upper_thresh)
    for name, value in (('interval', interval), ('lower_thresh', lower)):
        if value <= 0:
            raise ValueError(
                f"fold_interval() needs {name} to be positive, got "
                f"{name}={_describe_ratio(value)}: an interval is a frequency "
                f"ratio, and folding divides by it."
            )
    if upper <= lower:
        raise ValueError(
            f"fold_interval() needs upper_thresh above lower_thresh, got "
            f"lower_thresh={_describe_ratio(lower)} and "
            f"upper_thresh={_describe_ratio(upper)}: there is no window "
            f"between them to fold into."
        )
    if lower <= interval <= upper:
        return interval

    # Two reflections, one about each bound, multiply the interval by
    # (upper / lower)**2. So the reflections repeat with that period, and one
    # period above the lower bound is the window followed by its mirror image.
    period = (upper / lower) ** 2
    try:
        x = _walk_by_equave('fold_interval()', interval, period,
                            lower, lower * period)
    except ValueError:
        raise ValueError(
            f"fold_interval() cannot fold interval={_describe_ratio(interval)} "
            f"into the window [{_describe_ratio(lower)}, "
            f"{_describe_ratio(upper)}]: the window is too narrow for an "
            f"interval this far from it, and the exact result would be too "
            f"large a number to compute. Use a wider window, or an interval "
            f"nearer to it."
        ) from None
    return x if x <= upper else upper * upper / x

# A float frequency is folded one float multiplication at a time, as it always
# was, so every result keeps its exact float; the number of steps is counted
# first and a fold needing more than this many is refused. The old loop takes
# about 1.3 s for a million steps.
MAX_FLOAT_REDUCTION_STEPS = 1_000_000


def _float_steps(value, bound, step: float) -> float:
  """Estimated float multiplications by *step* (> 1.0) from *value* to *bound*."""
  try:
    return (abs(math.log(float(value)) - math.log(float(bound)))
            / math.log(step))
  except (ValueError, OverflowError, ZeroDivisionError):
    return math.inf


def _refuse_float_walk(freq, equave: Fraction, step: float,
                       steps: float) -> ValueError:
  """Build the refusal for a float fold that would take too many steps."""
  if step == 1.0:
    why = ("as a float the equave is exactly 1.0, so no number of float "
           "multiplications by it moves the frequency at all")
  elif math.isfinite(steps):
    why = (f"the equave is too narrow for a frequency this far from the "
           f"range: it takes about {steps:,.0f} float multiplications, past "
           f"the {MAX_FLOAT_REDUCTION_STEPS:,}-step ceiling")
  else:
    why = ("the equave is too narrow for a frequency this far from the "
           "range: it takes more float multiplications than a float can count")
  return ValueError(
      f"reduce_freq() cannot fold freq={freq!r} by "
      f"equave={_describe_ratio(equave)}: {why}. Past the ceiling the call "
      f"can stop responding for minutes or forever. Use a wider equave, or "
      f"bring the frequency nearer the range first."
  )


def _refuse_non_positive_upper(upper) -> ValueError:
  """Build the refusal for an upper bound no positive frequency can reach."""
  return ValueError(
      f"reduce_freq() needs upper > 0, got upper={upper!r}. Folding divides "
      f"the frequency by the equave until it is at or below upper, and no "
      f"number of divisions brings a positive frequency to zero or below: the "
      f"loop would never end (or, in floats, end at 0.0 after an underflow, "
      f"which is outside the range)."
  )


def _comparable_bound(bound):
  """*bound* in a form an exact frequency can be compared with and walked to.

  A finite real bound becomes its exact Fraction (see ``_exact``; a Fraction
  cannot be compared with a numpy longdouble, and ``Fraction()`` refuses
  numpy float16 and float32). An infinite or NaN bound becomes a float, which
  compares with a Fraction as it always did. A string is left alone, so the
  comparison raises the TypeError it always raised.
  """
  if isinstance(bound, str):
    return bound
  try:
    return _exact(bound)
  except (OverflowError, ValueError):
    return float(bound)


def _refuse_unreachable_lower(lower) -> ValueError:
  """Build the refusal for a lower bound no finite frequency can reach."""
  return ValueError(
      f"reduce_freq() needs a finite lower bound, got lower={lower!r}. "
      f"Folding multiplies the frequency by the equave until it is at or "
      f"above lower, and no number of multiplications reaches infinity: the "
      f"loop would never end."
  )


def reduce_freq(freq: float, lower: float = 27.5, upper: float = 4186, equave: Union[int, float, Fraction, str] = 2) -> float:
  """
  Fold a frequency into a bounded range by equave transposition.

  The frequency is multiplied by *equave* while it is below *lower*, then
  divided by it while it is above *upper*. A float frequency is stepped in
  floats; an int or Fraction frequency is stepped exactly, with the number
  of steps counted directly, and converted to a float at the end.

  Parameters
  ----------
  freq : float
      The frequency to fold.
  lower : float, optional
      Lower bound in Hertz. Default is 27.5 (A0).
  upper : float, optional
      Upper bound in Hertz. Default is 4186 (C8).
  equave : int, float, Fraction, or str, optional
      Interval of equivalence. Default is 2.

  Returns
  -------
  float
      The frequency folded into ``[lower, upper]``.

  Raises
  ------
  ValueError
      If *freq* is zero or negative, if *equave* is 1 or less, if *upper*
      is zero or negative, or if *lower* is positive infinity: the folding loop
      would never end. Also if
      *equave* is so close to the unison that a float fold would need more
      than ``MAX_FLOAT_REDUCTION_STEPS`` multiplications, or an exact fold a
      power of the equave larger than ``MAX_EXACT_REDUCTION_BITS`` bits.
  """
  equave = _exact(equave)
  if freq <= 0:
    raise _refuse_non_positive('reduce_freq()', 'freq', freq)
  if equave <= 1:
    raise _refuse_degenerate_equave('reduce_freq()', equave)
  if upper <= 0:
    raise _refuse_non_positive_upper(upper)
  if lower == math.inf:
    raise _refuse_unreachable_lower(lower)
  if isinstance(freq, numbers.Rational):
    # An int or Fraction times a Fraction stays exact, so the old loop walked
    # in exact Fractions that grow by about one equave's bits per step. Count
    # the steps instead; the exact value, and so its float, is unchanged.
    original = x = _exact(freq)
    lo, hi = _comparable_bound(lower), _comparable_bound(upper)
    if x < lo:
      x = _power_walk('reduce_freq()', original, x, equave, lo,
                      upward=True, label='freq')
    if x > hi:
      x = _power_walk('reduce_freq()', original, x, equave, hi,
                      upward=False, label='freq', strict=True)
    return float(x)
  # A float times a Fraction is a float times float(equave): keep that loop,
  # so each result keeps its exact float, but count its steps first. Rounding
  # can make a step near 1 + 2**-52 count up to twice, hence the backstop.
  limit = 2 * MAX_FLOAT_REDUCTION_STEPS + 2
  if freq < lower:
    step = float(equave)
    steps = _float_steps(freq, lower, step) if step > 1.0 else math.inf
    if steps > MAX_FLOAT_REDUCTION_STEPS:
      raise _refuse_float_walk(freq, equave, step, steps)
    original, taken = freq, 0
    while freq < lower:
      freq *= equave
      taken += 1
      if taken > limit:
        raise _refuse_float_walk(original, equave, step, taken)
  if freq > upper:
    step = float(equave)
    steps = _float_steps(freq, upper, step) if step > 1.0 else math.inf
    if steps > MAX_FLOAT_REDUCTION_STEPS:
      raise _refuse_float_walk(freq, equave, step, steps)
    original, taken = freq, 0
    while freq > upper:
      freq /= equave
      taken += 1
      if taken > limit:
        raise _refuse_float_walk(original, equave, step, taken)
  return float(freq)
