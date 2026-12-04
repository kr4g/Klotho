"""Every numeric type is accepted by the interval reducers (T13r2).

The exact rewrite of the reducers (docket OPS-29) converts its arguments to
Fractions. ``Fraction()`` itself refuses numpy float16, float32 and longdouble
(they are not ``float`` subclasses), so a conversion that leans on it turns a
call HEAD answered into a TypeError -- the defect the third T13r review found
in ``reduce_freq`` with an int frequency and a float32 bound.

Each test substitutes one argument of a hand-checked call with every numeric
type that can represent its value exactly, and expects the hand-derived
result. Every type HEAD accepted in a position must still be accepted there;
the change also accepts numpy float16, float32 and longdouble where HEAD's
``Fraction()`` refused them, and the tests hold it to that too. The few
substitutions HEAD refused and this change still refuses are listed in the
``*_rejected_by_head`` predicates. The expected values are worked out in the comments, not taken from
the code under test.
"""
import os
import signal
import subprocess
import sys
import textwrap
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from klotho.tonos.utils.interval_normalization import (
    equave_reduce,
    reduce_freq,
    reduce_interval,
    reduce_interval_relative,
)

@pytest.fixture(autouse=True)
def _fail_instead_of_hanging():
    """Fail a call that runs past 10 s instead of freezing the suite.

    On HEAD a numpy integer argument can wrap around (uint8(5) * 2**7 ...) and
    turn the old equave loop into one that never ends. SIGALRM interrupts the
    pure-Python loop in the main thread, where pytest runs the test.
    """
    def _timeout(signum, frame):
        raise TimeoutError("no result after 10 s -- the reduction did not terminate")
    previous = signal.signal(signal.SIGALRM, _timeout)
    signal.setitimer(signal.ITIMER_REAL, 10.0)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


NUMERIC_TYPES = [
    int, Fraction, float,
    np.int8, np.int16, np.int32, np.int64,
    np.uint8, np.uint16, np.uint32, np.uint64,
    np.float16, np.float32, np.float64, np.longdouble,
]


def _as(t, value):
    """*value* as type *t*, or None when *t* cannot hold it exactly."""
    value = Fraction(value)
    if t is int or issubclass(t, np.integer):
        if value.denominator != 1:
            return None
        if t is not int:
            info = np.iinfo(t)
            if not info.min <= value.numerator <= info.max:
                return None
        return t(value.numerator)
    if t is Fraction:
        return value
    converted = t(float(value))
    if Fraction(float(converted)) != value:
        return None
    return converted


def _substitutions(cases, head_rejects=lambda name, pos, t: False):
    """(case id, args) with one argument of each case replaced by each type.

    *head_rejects(name, pos, t)* names the substitutions HEAD (c551f08)
    already refused with a TypeError. Those are left out: this file guards
    against losing a type HEAD accepted, and widening those is not this
    change's job (they are filed as findings instead).
    """
    out = []
    for name, args, expected in cases:
        for pos in range(len(args)):
            for t in NUMERIC_TYPES:
                v = _as(t, args[pos])
                if v is None or head_rejects(name, pos, t):
                    continue
                new = list(args)
                new[pos] = v
                out.append(pytest.param(tuple(new), expected,
                                        id=f"{name}-arg{pos}-{t.__name__}"))
    return out


# equave_reduce: the window is [1, equave**n).
_EQUAVE_REDUCE = [
    # 5 / 2 = 5/2 >= 2, / 2 = 5/4 < 2 (octave fast path, downward).
    ("down-octave", (5, 2, 1), Fraction(5, 4)),
    # 3/8 * 2 = 3/4 < 1, * 2 = 3/2 (octave fast path, upward).
    ("up-octave", (Fraction(3, 8), 2, 1), Fraction(3, 2)),
    # 40 / 3 = 40/3, / 3 = 40/9, / 3 = 40/27 ~ 1.48 < 3.
    ("down-tritave", (40, 3, 1), Fraction(40, 27)),
    # 3/8 * 3 = 9/8 >= 1.
    ("up-tritave", (Fraction(3, 8), 3, 1), Fraction(9, 8)),
    # window [1, 9): 40 / 3 = 13.3 >= 9, / 3 = 40/9 ~ 4.44 < 9.
    ("two-tritaves", (40, 3, 2), Fraction(40, 9)),
]


def _n_equaves_rejected_by_head(name, pos, t):
    # HEAD: Fraction ** numpy.longdouble is a TypeError, so a longdouble
    # n_equaves was refused wherever the window was built.
    if pos == 2 and t is np.longdouble:
        return True
    # HEAD: the octave fast path shifts by n_equaves (q << n_equaves), a
    # TypeError for any non-integer type once the interval is >= 1.
    return (pos == 2 and name == "down-octave"
            and not (t is int or issubclass(t, np.integer)))


@pytest.mark.parametrize("args,expected",
                         _substitutions(_EQUAVE_REDUCE,
                                        _n_equaves_rejected_by_head))
def test_equave_reduce_accepts_every_numeric_type(args, expected):
    result = equave_reduce(*args)
    assert result == expected
    assert isinstance(result, Fraction)


# reduce_interval: the window is [1/equave**n, equave**n).
_REDUCE_INTERVAL = [
    # 40 / 3 / 3 / 3 = 40/27 ~ 1.48, inside [1/3, 3).
    ("down", (40, 3, 1), Fraction(40, 27)),
    # 1/16 * 3 = 3/16 = 0.1875 < 1/3, * 3 = 9/16 = 0.5625 >= 1/3.
    ("up", (Fraction(1, 16), 3, 1), Fraction(9, 16)),
    # window [1/9, 9): 40 / 3 = 13.3 >= 9, / 3 = 40/9 < 9.
    ("two-equaves", (40, 3, 2), Fraction(40, 9)),
]


@pytest.mark.parametrize("args,expected",
                         _substitutions(_REDUCE_INTERVAL,
                                        _n_equaves_rejected_by_head))
def test_reduce_interval_accepts_every_numeric_type(args, expected):
    result = reduce_interval(*args)
    assert result == expected
    assert isinstance(result, Fraction)


# reduce_interval_relative(target, source, equave): the transposition of
# target (after raising it to >= 1) nearest to source (raised to >= 1).
_RELATIVE = [
    # 5 is 2 from 3; 5/2 is 1/2 from 3; 5/4 is 7/4 from 3 -> 5/2.
    ("down", (5, 3, 2), Fraction(5, 2)),
    # 1/4 -> 3/4 -> 9/4 (raised); 9/4 is 27/4 from 9, 27/4 is 9/4 from 9,
    # 81/4 is 45/4 from 9 -> 27/4.
    ("up", (Fraction(1, 4), 9, 3), Fraction(27, 4)),
    # source 1/2 -> 1; 7/4 is 3/4 from 1, 7/8 is 1/8, 7/16 is 9/16 -> 7/8.
    ("source-raised", (7, Fraction(1, 2), 2), Fraction(7, 8)),
]


@pytest.mark.parametrize("args,expected", _substitutions(_RELATIVE))
def test_reduce_interval_relative_accepts_every_numeric_type(args, expected):
    result = reduce_interval_relative(*args)
    assert result == expected
    assert isinstance(result, Fraction)


# reduce_freq(freq, lower, upper, equave): multiply while < lower, divide
# while > upper, return a float. Values are chosen so the float loop is exact.
_FREQ = [
    # 5 * 3 = 15 < 25, * 3 = 45 >= 25.
    ("up", (5, 25, 100, 3), 45.0),
    # 5000 / 2 = 2500, 1250, 625, 312.5, 156.25, 78.125 <= 100.
    ("down", (5000, 25, 100, 2), 78.125),
    # The T13r round-3 case: 10 * 2 = 20, * 2 = 40 >= 27.5 (float bound).
    ("up-half-bound", (10, Fraction(55, 2), 4186, 2), 40.0),
    # 9000 / 2 = 4500 > 4186, / 2 = 2250 <= 4186.
    ("down-a0-c8", (9000, Fraction(55, 2), 4186, 2), 2250.0),
]


def _freq_rejected_by_head(name, pos, t):
    # HEAD and this change both step a non-Rational frequency in its own
    # type: numpy.longdouble * Fraction is a TypeError, so a longdouble
    # frequency that has to move was refused.
    return pos == 0 and t is np.longdouble


@pytest.mark.parametrize("args,expected",
                         _substitutions(_FREQ, _freq_rejected_by_head))
def test_reduce_freq_accepts_every_numeric_type(args, expected):
    result = reduce_freq(*args)
    assert result == expected
    assert type(result) is float


# The reported defect, one assertion per bound: an exact (int, Fraction or
# numpy int) frequency that must move, against a numpy float32 or float16
# bound. HEAD returned these floats; the T13r patch raised TypeError.
@pytest.mark.parametrize("freq", [10, Fraction(10), np.int64(10)])
@pytest.mark.parametrize("bound_type", [np.float16, np.float32])
def test_reduce_freq_exact_freq_with_a_numpy_float_lower_bound(freq, bound_type):
    # 10 -> 20 -> 40 >= 27.5
    assert reduce_freq(freq, bound_type(27.5), 4186) == 40.0


@pytest.mark.parametrize("freq", [9000, Fraction(9000), np.int64(9000)])
@pytest.mark.parametrize("bound_type", [np.float16, np.float32])
def test_reduce_freq_exact_freq_with_a_numpy_float_upper_bound(freq, bound_type):
    # float16(4186) is 4184 (an 11-bit significand); float32(4186) is 4186.
    # 9000 -> 4500 > either, -> 2250 <= either.
    assert reduce_freq(freq, 27.5, bound_type(4186)) == 2250.0


# Non-finite bounds with an exact frequency. HEAD compared the bound as it
# was: an infinite or NaN upper never stops the fold, and an infinite lower
# multiplied forever. The T13r patch converted the bound with Fraction(),
# which raises OverflowError for infinity.
@pytest.mark.parametrize("freq", [10, Fraction(10), np.int64(10)])
@pytest.mark.parametrize("upper", [float("inf"), np.float32("inf")])
def test_reduce_freq_exact_freq_with_an_infinite_upper_bound(freq, upper):
    # 10 -> 20 -> 40 >= 25; nothing is above infinity.
    assert reduce_freq(freq, 25, upper) == 40.0


@pytest.mark.parametrize("freq", [5000, Fraction(5000)])
def test_reduce_freq_exact_freq_with_a_nan_upper_bound(freq):
    # 5000 >= 25 and 5000 > nan is False, so nothing moves, as on HEAD.
    assert reduce_freq(freq, 25, float("nan")) == 5000.0


_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("freq", ["10", "Fraction(10)", "np.int64(10)", "10.0"])
def test_reduce_freq_infinite_lower_bound_is_refused(freq):
    # No finite number of multiplications reaches infinity; HEAD looped
    # forever, so the call runs in a child interpreter with a timeout.
    code = textwrap.dedent(f"""
        import os, klotho
        assert os.path.realpath(klotho.__file__).startswith(
            os.path.realpath({str(_ROOT)!r})), klotho.__file__
        import numpy as np
        from fractions import Fraction
        from klotho.tonos.utils.interval_normalization import reduce_freq
        try:
            reduce_freq({freq}, float("inf"), 100)
        except ValueError as e:
            print("REFUSED", "lower" in str(e))
        else:
            print("RETURNED")
    """)
    env = dict(os.environ, PYTHONPATH=str(_ROOT))
    try:
        proc = subprocess.run([sys.executable, "-c", code], cwd=str(_ROOT),
                              env=env, capture_output=True, text=True,
                              timeout=20)
    except subprocess.TimeoutExpired:
        pytest.fail("reduce_freq with lower=inf gave no result after 20 s")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "REFUSED True"


# Review round 2 of T13r2: an exact landing on a bound. HEAD's loops are
# ``while freq < lower: freq *= equave`` and ``while freq > upper: freq /=
# equave``, so a frequency that lands exactly on a bound stops there. The exact
# path's downward walk carries strict=True for that; nothing else pinned it.
# Hand check: 120 > 60, 120/2 = 60 is not > 60, so the fold stops at 60.
# Upward: 15 < 30, 15*2 = 30 is not < 30, so it stops at 30.
# A numpy.longdouble frequency against a Fraction bound is left out: HEAD
# compared them directly (longdouble < Fraction is a TypeError) and this change
# keeps that refusal, as _freq_rejected_by_head records.
def _landing_pairs():
    return [pytest.param(f, b, id=f"freq_{f.__name__}-bound_{b.__name__}")
            for f in NUMERIC_TYPES for b in NUMERIC_TYPES
            if not (f is np.longdouble and b is Fraction)]


@pytest.mark.parametrize("freq_type,bound_type", _landing_pairs())
def test_reduce_freq_stops_on_an_exact_landing_on_upper(freq_type, bound_type):
    assert reduce_freq(freq_type(120), 10, bound_type(60)) == 60.0


@pytest.mark.parametrize("freq_type,bound_type", _landing_pairs())
def test_reduce_freq_stops_on_an_exact_landing_on_lower(freq_type, bound_type):
    assert reduce_freq(freq_type(15), bound_type(30), 100) == 30.0


@pytest.mark.parametrize("freq", [8372, Fraction(8372), np.int64(8372), 8372.0])
def test_reduce_freq_exact_landing_on_the_default_upper(freq):
    # 8372 > 4186, and 8372/2 = 4186 is not > 4186: the fold stops at 4186.
    assert reduce_freq(freq, 27.5, 4186) == 4186.0
