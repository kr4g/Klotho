"""equave_reduce / reduce_interval: a near-unison equave terminates, n_equaves <= 0 is refused.

Docket rows:

* OPS-29 -- ``equave_reduce(Fraction(3, 2), Fraction(1000001, 1000000))`` gave
  no result after 120 s: the reduction divided by the equave one step at a
  time over exact Fractions that grow by about one equave's worth of bits per
  step. ``reduce_interval`` carries the same loop.
* AUD-147 -- ``equave_reduce(5, 2, n_equaves=0)`` returned 5/8 and
  ``equave_reduce(5, 3, n_equaves=0)`` returned 5/9, outside the documented
  range ``[1, equave**n_equaves)`` (empty for n = 0); ``n_equaves=-1`` leaked a
  raw "negative shift count" from the octave fast path and returned a value on
  the general path.

Calls that hung on the unfixed code run in a subprocess with a timeout, so
this file fails rather than freezes the suite when the fix is absent.

Expected values come from the docket rows, from hand calculation, or from the
reference loop below (an independent copy of the documented semantics), never
from the code under test.
"""
import math
import os
import subprocess
import sys
import textwrap
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from klotho.tonos.utils.interval_normalization import equave_reduce, reduce_interval, reduce_freq

ROOT = Path(__file__).resolve().parents[1]
NEAR_UNISON = Fraction(1000001, 1000000)


def _run_isolated(code: str, timeout: float = 20.0) -> str:
    """Run *code* against this checkout's klotho in a fresh interpreter.

    Returns its stdout. A call that hangs fails the test with a timeout
    instead of freezing pytest.
    """
    prelude = textwrap.dedent(f"""
        import klotho, os
        assert os.path.realpath(klotho.__file__).startswith(os.path.realpath({str(ROOT)!r})), klotho.__file__
        from fractions import Fraction
        from klotho.tonos.utils.interval_normalization import equave_reduce, reduce_interval
    """)
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    try:
        proc = subprocess.run(
            [sys.executable, "-c", prelude + textwrap.dedent(code)],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"no result after {timeout} s -- the reduction still walks one equave at a time")
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _reference_walk(x, e, lower, upper):
    """The documented semantics, one equave at a time (only for cheap cases)."""
    x, e = Fraction(x), Fraction(e)
    while x < lower:
        x *= e
    while x >= upper:
        x /= e
    return x


def _is_integral_power(ratio: Fraction, e: Fraction) -> bool:
    """True when ratio == e**m exactly for some integer m (independent check)."""
    m = round((math.log(ratio.numerator) - math.log(ratio.denominator))
              / (math.log(e.numerator) - math.log(e.denominator)))
    return e ** m == ratio if m >= 0 else e ** (-m) == 1 / ratio


# --- OPS-29: near-unison rational equave -------------------------------------

def test_ops29_docket_case_refuses_instead_of_hanging():
    out = _run_isolated("""
        try:
            r = equave_reduce(Fraction(3, 2), Fraction(1000001, 1000000))
            print("RESULT", r.numerator.bit_length())
        except ValueError as exc:
            print("REFUSED", exc)
    """)
    assert out.startswith("REFUSED"), out[:300]


def test_ops29_refusal_names_the_equave_and_the_interval():
    out = _run_isolated("""
        try:
            equave_reduce(Fraction(3, 2), Fraction(1000001, 1000000))
        except ValueError as exc:
            print(exc)
    """)
    assert "1000001/1000000" in out
    assert "3/2" in out


def test_ops29_reduce_interval_sibling_refuses_instead_of_hanging():
    out = _run_isolated("""
        try:
            r = reduce_interval(Fraction(3, 2), Fraction(1000001, 1000000))
            print("RESULT", r.numerator.bit_length())
        except ValueError as exc:
            print("REFUSED", exc)
    """)
    assert out.startswith("REFUSED"), out[:300]


def test_ops29_affordable_near_unison_walk_returns_the_exact_reduction():
    # Guard, not a red test. 103/100 is ~51.2 cents and the equave ~0.00173
    # cents, so about 29,560 divisions and a result of ~589,000 bits. The
    # unfixed loop returns it in ~8 s (measured 2026-12-04); counting the
    # steps directly must return the same member of the equivalence class,
    # not refuse it. The result cannot be printed in decimal (CPython's
    # 4300-digit limit), hence the hex transport.
    out = _run_isolated("""
        r = equave_reduce(Fraction(103, 100), Fraction(1000001, 1000000))
        print(hex(r.numerator), hex(r.denominator))
    """, timeout=30.0)
    num, den = (int(t, 16) for t in out.split())
    r = Fraction(num, den)
    # Range [1, equave), and the same equivalence class as the input.
    assert 1 <= r < NEAR_UNISON
    assert _is_integral_power(Fraction(103, 100) / r, NEAR_UNISON)


def test_ops29_affordable_near_unison_walk_upward_is_exact():
    out = _run_isolated("""
        r = equave_reduce(Fraction(100, 103), Fraction(1000001, 1000000))
        print(hex(r.numerator), hex(r.denominator))
    """, timeout=30.0)
    num, den = (int(t, 16) for t in out.split())
    r = Fraction(num, den)
    assert 1 <= r < NEAR_UNISON
    assert _is_integral_power(r / Fraction(100, 103), NEAR_UNISON)


def test_ops29_equave_below_float_resolution_is_refused():
    # 1 + 2**-60 is a real equave (> 1) whose size is invisible to a float;
    # the walk is astronomically long, so it must refuse, not divide by zero.
    out = _run_isolated("""
        try:
            equave_reduce(Fraction(3, 2), Fraction(2**60 + 1, 2**60))
            print("RESULT")
        except ValueError as exc:
            print("REFUSED")
    """)
    assert out.strip() == "REFUSED"


# Exactness guard: these cases are cheap for the loop, and the direct count
# must return exactly what the loop returns.
_CASES = [
    (x, e, n)
    for e in [Fraction(3), Fraction(3, 2), Fraction(5, 4), Fraction(81, 80),
              Fraction(32805, 32768), Fraction(2), Fraction(9, 4)]
    for x in [Fraction(1), Fraction(1, 7), Fraction(7), Fraction(3, 2),
              Fraction(1000, 3), Fraction(3, 1000), Fraction(64), Fraction(1, 64)]
    for n in [1, 2, 3]
]


@pytest.mark.parametrize("x,e,n", _CASES)
def test_equave_reduce_matches_the_reference_loop(x, e, n):
    assert equave_reduce(x, e, n) == _reference_walk(x, e, 1, e ** n)


@pytest.mark.parametrize("x,e,n", _CASES)
def test_reduce_interval_matches_the_reference_loop(x, e, n):
    assert reduce_interval(x, e, n) == _reference_walk(x, e, 1 / e ** n, e ** n)


def test_landing_exactly_on_a_power_of_the_equave():
    # Hand: (81/80)**7 divided by (81/80) seven times is exactly 1.
    e = Fraction(81, 80)
    assert equave_reduce(e ** 7, e) == 1
    # And e**7 * e**-7 from below: (81/80)**-7 multiplied seven times is 1.
    assert equave_reduce(e ** -7, e) == 1


# --- AUD-147: n_equaves <= 0 -------------------------------------------------

def test_aud147_n_equaves_zero_octave_is_refused():
    with pytest.raises(ValueError, match="n_equaves"):
        equave_reduce(5, 2, n_equaves=0)


def test_aud147_n_equaves_zero_non_octave_is_refused():
    with pytest.raises(ValueError, match="n_equaves"):
        equave_reduce(5, 3, n_equaves=0)


def test_aud147_negative_n_equaves_octave_is_refused_with_the_house_message():
    # The unfixed fast path raised "negative shift count" -- a ValueError too,
    # so the match on the argument name is what makes this test meaningful.
    with pytest.raises(ValueError, match="n_equaves"):
        equave_reduce(5, 2, n_equaves=-1)


def test_aud147_negative_n_equaves_non_octave_is_refused():
    with pytest.raises(ValueError, match="n_equaves"):
        equave_reduce(5, 3, n_equaves=-1)


# --- Review round 1: the third sibling, and two contrived-equave edges -------

def _reference_relative(target, source, equave):
    """An independent copy of reduce_interval_relative's documented search:
    raise target and source to >= 1, then probe one equave up and one down
    per round, keeping a probe only when it is strictly closer to source."""
    t, s, e = Fraction(target), Fraction(source), Fraction(equave)
    while t < 1:
        t *= e
    while s < 1:
        s *= e
    best, dist = t, abs(s - t)
    up = down = t
    while True:
        up *= e
        down /= e
        if abs(s - up) < dist:
            best, dist = up, abs(s - up)
        elif abs(s - down) < dist:
            best, dist = down, abs(s - down)
        else:
            return best


def test_ops29_reduce_interval_relative_sibling_terminates():
    # Round-1 review: the third public sibling still walked one equave at a
    # time and was killed by a 30 s timeout on exactly this call. Walking
    # 3/2 down to 1 by 1000001/1000000 takes ~405,465 steps (hand: ln 1.5 /
    # ln 1.000001), past the exact-power ceiling, so it must refuse.
    out = _run_isolated("""
        from klotho.tonos.utils.interval_normalization import reduce_interval_relative
        try:
            r = reduce_interval_relative(Fraction(3, 2), 1, Fraction(1000001, 1000000))
            print("RESULT", r.numerator.bit_length())
        except ValueError as exc:
            print("REFUSED", exc)
    """)
    assert out.startswith("REFUSED"), out[:300]
    assert "1000001/1000000" in out and "3/2" in out


def test_ops29_reduce_interval_relative_affordable_near_unison_walk():
    # Guard: 103/100 folded toward 1 by 1000001/1000000 is ~29,560 steps,
    # under the ceiling, so it must return the closest transposition exactly.
    out = _run_isolated("""
        from klotho.tonos.utils.interval_normalization import reduce_interval_relative
        r = reduce_interval_relative(Fraction(103, 100), 1, Fraction(1000001, 1000000))
        print(hex(r.numerator), hex(r.denominator))
    """, timeout=30.0)
    num, den = (int(t, 16) for t in out.split())
    r = Fraction(num, den)
    e = NEAR_UNISON
    assert _is_integral_power(Fraction(103, 100) / r, e)
    assert abs(r - 1) < abs(r / e - 1)
    assert abs(r - 1) <= abs(r * e - 1)


def test_reduce_interval_relative_ties_keep_the_nearer_transposition():
    from klotho.tonos.utils.interval_normalization import reduce_interval_relative
    # Hand: from 1 toward 2 by 3, the candidates 1 and 3 are both 1 away;
    # only a strictly closer probe is taken, so 1 stays.
    assert reduce_interval_relative(1, 2, 3) == 1
    # Hand: from 3 toward 2 by 3, the candidates 3 and 1 are both 1 away; 3 stays.
    assert reduce_interval_relative(3, 2, 3) == 3
    # Hand: 5 toward 3/2 by 2 -> 5, 5/2, 5/4: distances 7/2, 1, 1/4 -> 5/4.
    assert reduce_interval_relative(5, Fraction(3, 2), 2) == Fraction(5, 4)
    # Hand: 1 toward 7 by 2 -> 1, 2, 4, 8: distances 6, 5, 3, 1 -> 8.
    assert reduce_interval_relative(1, 7, 2) == 8


_RELATIVE_CASES = [
    (t, s, e)
    # The reference probes up and down in lockstep, so both probes grow;
    # the schisma is left out because that makes it take seconds per case.
    for e in [Fraction(2), Fraction(3), Fraction(3, 2), Fraction(5, 4),
              Fraction(81, 80)]
    for t in [Fraction(1), Fraction(1, 7), Fraction(7), Fraction(3, 2),
              Fraction(1000, 3), Fraction(3, 1000)]
    for s in [Fraction(1), Fraction(5, 4), Fraction(1, 5), Fraction(40),
              Fraction(9, 8), Fraction(1, 3)]
]


@pytest.mark.parametrize("t,s,e", _RELATIVE_CASES)
def test_reduce_interval_relative_matches_the_reference_search(t, s, e):
    from klotho.tonos.utils.interval_normalization import reduce_interval_relative
    assert reduce_interval_relative(t, s, e) == _reference_relative(t, s, e)


def test_refusal_for_a_1020_bit_near_unison_equave_is_a_value_error():
    # Round-1 review: the refusal text computed the digit count through a
    # float and raised OverflowError ("int too large to convert to float")
    # for equaves of ~1020 bits near the unison, instead of the ValueError.
    out = _run_isolated("""
        e = Fraction(2**1020 + 1, 2**1020)
        for fn in (equave_reduce, reduce_interval):
            try:
                fn(Fraction(3, 2), e)
                print(fn.__name__, "RESULT")
            except Exception as exc:
                print(fn.__name__, type(exc).__name__)
    """)
    assert out.split() == ["equave_reduce", "ValueError",
                           "reduce_interval", "ValueError"], out


# e - 1 = 2**-1100 is below the smallest float, so ln(e) underflows to 0.0.
_SUBFLOAT = Fraction(2**1100 + 1, 2**1100)


@pytest.mark.parametrize("k", [1, 3])
def test_a_few_steps_by_a_sub_float_equave_are_computed(k):
    # Hand: e**k divided by e k times is exactly 1. The unfixed loop returned
    # 1 instantly; the round-1 change refused it.
    assert equave_reduce(_SUBFLOAT ** k, _SUBFLOAT) == 1


def test_one_step_up_by_a_sub_float_equave_is_computed():
    # Hand: 1/e times e is 1.
    assert equave_reduce(1 / _SUBFLOAT, _SUBFLOAT) == 1


def test_reduce_interval_one_step_by_a_sub_float_equave_is_computed():
    # Hand: window [1/e, e); e is at the top bound, one division gives 1.
    assert reduce_interval(_SUBFLOAT, _SUBFLOAT) == 1


def test_a_long_walk_by_a_sub_float_equave_is_still_refused():
    # ln(3/2) / ln(e) is ~0.405 * 2**1100 steps, past any ceiling. The unfixed
    # loop never returns on this call, so it runs isolated (round-2 review: it
    # used to run in-process and froze the suite instead of failing).
    out = _run_isolated("""
        e = Fraction(2**1100 + 1, 2**1100)
        try:
            equave_reduce(Fraction(3, 2), e)
            print("RESULT")
        except ValueError as exc:
            print("REFUSED", exc)
    """)
    assert out.startswith("REFUSED"), out[:300]
    assert "equave" in out


# --- Round-2 review: reduce_freq, the fourth sibling --------------------------

def _reference_reduce_freq(freq, lower=27.5, upper=4186, equave=2):
    """HEAD's loop, verbatim (only for cheap cases)."""
    equave = Fraction(equave)
    while freq < lower:
        freq *= equave
    while freq > upper:
        freq /= equave
    return float(freq)


def test_ops29_reduce_freq_by_an_equave_that_is_1_0_as_a_float_is_refused():
    # float(1 + 2**-60) == 1.0, so a float frequency never moves: the unfixed
    # loop spun forever on this call.
    out = _run_isolated("""
        from klotho.tonos.utils.interval_normalization import reduce_freq
        try:
            print("RESULT", reduce_freq(10000.0, equave=Fraction(2**60 + 1, 2**60)))
        except ValueError as exc:
            print("REFUSED", exc)
    """)
    assert out.startswith("REFUSED"), out[:300]
    assert "reduce_freq" in out and str(2**60 + 1) + "/" + str(2**60) in out


def test_ops29_reduce_freq_long_float_walk_is_refused():
    # Hand: ln(10000 / 4186) / ln(1 + 1e-9) is about 8.7e8 float steps.
    out = _run_isolated("""
        from klotho.tonos.utils.interval_normalization import reduce_freq
        try:
            print("RESULT", reduce_freq(10000.0, equave=Fraction(1000000001, 1000000000)))
        except ValueError as exc:
            print("REFUSED", exc)
    """)
    assert out.startswith("REFUSED"), out[:300]
    assert "1000000001/1000000000" in out and "freq" in out


def test_ops29_reduce_freq_long_exact_walk_from_an_int_is_refused():
    # An int frequency walks in exact Fractions: ~871,000 steps of a 20-bit
    # equave is ~17M bits, past the exact ceiling. The unfixed loop hung.
    out = _run_isolated("""
        from klotho.tonos.utils.interval_normalization import reduce_freq
        try:
            print("RESULT", reduce_freq(10000, equave=Fraction(1000001, 1000000)))
        except ValueError as exc:
            print("REFUSED", exc)
    """)
    assert out.startswith("REFUSED"), out[:300]
    assert "1000001/1000000" in out


@pytest.mark.parametrize("freq", [4200.0, 4200, Fraction(4200)])
def test_reduce_freq_affordable_near_unison_walk_matches_the_loop(freq):
    # Guard: ~3,340 steps. A float frequency walks in floats and an int or
    # Fraction one in exact Fractions; the two give different floats on HEAD
    # (4185.99959368718 against 4185.999593685986) and both must be kept.
    e = Fraction(1000001, 1000000)
    assert reduce_freq(freq, equave=e) == _reference_reduce_freq(freq, equave=e)


_FREQ_CASES = [
    (f, lo, hi, e)
    for e in [2, 3, Fraction(3, 2), "3/2", 1.5, Fraction(81, 80), 2.0]
    for f in [440.0, 0.1, 1e6, 27.5, 4186.0, 4186, 440, Fraction(1, 7), 9000,
              np.float64(33.3), np.float32(5000.0)]
    for lo, hi in [(27.5, 4186), (100, 200), (Fraction(3, 2), 1000.5)]
]


@pytest.mark.parametrize("f,lo,hi,e", _FREQ_CASES)
def test_reduce_freq_matches_the_old_loop(f, lo, hi, e):
    # Guard (green on HEAD by design): every affordable call keeps its exact float.
    assert reduce_freq(f, lo, hi, e) == _reference_reduce_freq(f, lo, hi, e)


def test_reduce_freq_non_positive_upper_is_refused():
    # No number of divisions brings a positive frequency to or below 0: HEAD
    # hung (so this runs isolated), or returned 0.0 once a float underflowed,
    # which is outside [lower, upper].
    out = _run_isolated("""
        from klotho.tonos.utils.interval_normalization import reduce_freq
        for freq in (440.0, 440):
            for upper in (0, -1, 0.0):
                try:
                    print("RESULT", reduce_freq(freq, upper=upper))
                except ValueError as exc:
                    print("REFUSED", "upper=" in str(exc))
    """)
    assert out.split("\n")[:6] == ["REFUSED True"] * 6, out[:300]


# --- Round-2 review: numpy integers ---------------------------------------------

def test_numpy_integer_equave_reduces_like_an_int():
    from klotho.tonos.utils.interval_normalization import (
        reduce_interval_relative, reduce_sequence_relative)
    three = np.int64(3)
    # Hand: 7/3 is in [1, 3) and in [1/3, 3).
    assert equave_reduce(7, three) == Fraction(7, 3)
    assert reduce_interval(7, three) == Fraction(7, 3)
    # Hand: 7, 7/3, 7/9, 7/27 lie 6, 4/3, 2/9, 20/27 from 1 -> 7/9.
    assert reduce_interval_relative(7, 1, three) == Fraction(7, 9)
    # Hand, forward pass: 7 toward 1 -> 7/9; 1 toward 7/9 (raised to 7/3) -> 3.
    # Backward pass: 3 toward 11 -> 9; 7/9 (raised to 7/3) toward 9 -> 7.
    assert reduce_sequence_relative([1, 7, 1, 11], three) == [1, 7, 9, 11]


def test_numpy_integer_equave_in_harmonic_tree():
    from klotho.tonos import HarmonicTree
    tree = HarmonicTree(root=1, children=(1, 3, 5, 7, 11), equave=np.int64(3), span=1)
    # Hand: folded into [1/3, 3): 1, 3 -> 1, 5/3, 7/3, 11/3 -> 11/9.
    assert [str(r) for r in tree.ratios] == ['1', '1', '5/3', '7/3', '11/9']


def test_numpy_integer_interval_refusal_names_it():
    # ~1.1M steps of a 20-bit equave: refused, naming the interval. HEAD
    # walked it one step at a time and never returned, so it runs isolated.
    out = _run_isolated("""
        import numpy as np
        try:
            equave_reduce(np.int64(3), Fraction(1000001, 1000000))
            print("RESULT")
        except ValueError as exc:
            print("REFUSED", exc)
    """)
    assert out.startswith("REFUSED") and "interval=3 " in out, out[:300]


@pytest.mark.parametrize("e", [3, 2])
def test_numpy_integer_n_equaves_is_exact(e):
    # Hand: e**100 is at or above e**91, so it is divided down to e**90. A
    # numpy n_equaves made e**91 an overflowing int64 on HEAD (OverflowError
    # for e = 3, a hang in the octave path for e = 2).
    out = _run_isolated(f"""
        import numpy as np
        print(equave_reduce({e}**100, {e}, np.int64(91)) == {e}**90)
    """)
    assert out.split() == ["True"], out


# -- Review round 1 of T13r2: a non-finite n_equaves -----------------------------
#
# HEAD compared the interval with ``equave**n_equaves`` as it stood, so an
# infinite count gave the window [1, inf) (equave_reduce) or (0, inf)
# (reduce_interval) and returned a value. The exact walk must keep doing that
# rather than fail to turn infinity into a Fraction. A NaN count names no
# window at all, so equave_reduce refuses it with the same house message as a
# count below 1.

_INFINITIES = [float("inf"), np.float64("inf"), np.float32("inf")]


@pytest.mark.parametrize("inf", _INFINITIES, ids=lambda v: type(v).__name__)
def test_infinite_n_equaves_leaves_an_interval_above_unison_unchanged(inf):
    # Window [1, inf): 5 is already inside it.
    assert equave_reduce(5, 3, inf) == Fraction(5)
    # Window (0, inf) for reduce_interval: 5 is inside it.
    assert reduce_interval(5, 3, inf) == Fraction(5)


@pytest.mark.parametrize("inf", _INFINITIES, ids=lambda v: type(v).__name__)
def test_infinite_n_equaves_still_raises_a_sub_unison_interval(inf):
    # 1/5 -> 3/5 -> 9/5, the first value at or above 1 (hand calculation).
    assert equave_reduce(Fraction(1, 5), 3, inf) == Fraction(9, 5)
    # reduce_interval's lower bound is 1/inf = 0, so 1/5 is already inside.
    assert reduce_interval(Fraction(1, 5), 3, inf) == Fraction(1, 5)


@pytest.mark.parametrize("nan", [float("nan"), np.float64("nan"), np.float32("nan")],
                         ids=lambda v: type(v).__name__)
@pytest.mark.parametrize("equave", [3, 2])
def test_nan_n_equaves_gets_the_house_refusal(nan, equave):
    with pytest.raises(ValueError, match=r"n_equaves >= 1"):
        equave_reduce(5, equave, nan)


def test_negative_infinite_n_equaves_gets_the_house_refusal():
    # HEAD looped forever here: the window [1, 0) can never be reached. Run
    # isolated so the test fails instead of freezing pytest on unfixed code.
    out = _run_isolated("""
        try:
            equave_reduce(5, 3, float("-inf"))
        except ValueError as e:
            print("REFUSED", e)
    """)
    assert out.startswith("REFUSED"), out
    assert "n_equaves >= 1" in out


# -- Review round 1 of T13r2: the cost model in the docstring --------------------

def test_equave_reduce_docstring_does_not_claim_a_cost_independent_of_the_walk():
    # The work is one power equave**k of about k * bits bits, so the cost grows
    # with the number of equaves walked; the docstring's own Raises section
    # refuses walks past MAX_EXACT_REDUCTION_BITS for that reason.
    doc = " ".join(equave_reduce.__doc__.split())
    assert "does not grow" not in doc
    assert "MAX_EXACT_REDUCTION_BITS" in doc.split("Parameters")[0]


def test_reduce_interval_with_an_unreachable_infinite_lower_bound_is_refused():
    # 3 ** np.float64(-1000) underflows to 0.0 and 1/0.0 in numpy is inf (with a
    # warning, not a ZeroDivisionError), so the window's lower bound is
    # infinite. HEAD's loop ``while x < inf: x *= 3`` never ended; the change
    # refuses it with a message that names the bound.
    out = _run_isolated("""
        import warnings, numpy as np
        warnings.simplefilter("ignore")
        try:
            reduce_interval(Fraction(1, 5), 3, np.float64(-1000))
        except ValueError as e:
            print("REFUSED", e)
    """)
    assert out.startswith("REFUSED"), out
    assert "lower bound is inf" in out


# -- Review round 2 of T13r2: 0 < n_equaves < 1 ----------------------------------
#
# The refusal of n_equaves < 1 stays (AUD-147 asks for n_equaves >= 1), but its
# stated reason must be true for every refused count. For 0 < n < 1 the window
# [1, equave**n) is not empty; it is narrower than one equave, so some
# intervals have no transposition inside it. Hand check for equave 3, n = 0.5:
# the window is [1, 1.732...); the transpositions of 2 are ..., 2/3, 2, 6, ...,
# and none lies in it (HEAD's loop returned 2/3, below 1, against the
# documented range).

@pytest.mark.parametrize("n", [0.5, Fraction(1, 2), np.float64(0.5),
                               np.float32(0.5), 1e-300],
                         ids=lambda v: f"{type(v).__name__}-{v}")
def test_fractional_n_equaves_refusal_states_a_true_reason(n):
    with pytest.raises(ValueError, match="narrower than one equave"):
        equave_reduce(Fraction(3, 2), 3, n)


def test_equave_reduce_docstring_does_not_call_every_sub_one_window_empty():
    doc = " ".join(equave_reduce.__doc__.split())
    assert "less than 1, because the window ``[1, equave^n_equaves)`` is then empty" not in doc
    assert "narrower than one equave" in doc
