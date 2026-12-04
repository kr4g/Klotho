"""Overnight T25: refusals and exactness in klotho.tonos.utils.intervals.

Docket rows: OPS-30 / AUD-54 (split_partial hang and bare errors), TONOS-39
(indigestibility truncation), TONOS-42 (ratio_to_cents refusals and default
rounding), TONOS-7 (harmonic_distance overflow and floats).

Every expected value below is derived by hand or with ``math`` directly, never
by running the function under test.
"""
import math
import signal
from fractions import Fraction

import pytest

from klotho.tonos import (
    harmonic_distance,
    indigestibility,
    ratio_to_cents,
    split_partial,
)


class _Timeout(Exception):
    pass


def _call_with_alarm(fn, *args, seconds=2):
    def handler(signum, frame):
        raise _Timeout()

    old = signal.signal(signal.SIGALRM, handler)
    signal.alarm(seconds)
    try:
        return fn(*args)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


# --- OPS-30 / AUD-54: split_partial ---------------------------------------

def test_split_partial_float_1_1_terminates_and_names_eleven_tenths():
    # 1.1 names 11/10. Smallest a0 with a0 * (1/10) / 2 an integer is 20,
    # common difference 1: [20, 21, 22], and 22/20 = 11/10.
    try:
        result = _call_with_alarm(split_partial, 1.1, 2)
    except _Timeout:
        pytest.fail("split_partial(1.1, 2) did not return within 2 s")
    assert result.harmonics == [20, 21, 22]
    assert result.k == 20


def test_split_partial_float_1901_955_terminates():
    # 1901.955 names 380391/200. p - q = 380191 (odd, not a multiple of 5),
    # q * n = 400, gcd = 1, so k = 400 and d = 380191:
    # [400, 380591, 760782]; 760782 / 400 = 380391 / 200.
    try:
        result = _call_with_alarm(split_partial, 1901.955, 2)
    except _Timeout:
        pytest.fail("split_partial(1901.955, 2) did not return within 2 s")
    assert result.harmonics == [400, 380591, 760782]


def test_split_partial_n_zero_is_refused_with_a_value_error():
    with pytest.raises(ValueError, match="n"):
        split_partial("3/2", 0)


def test_split_partial_negative_n_is_refused_with_a_value_error():
    with pytest.raises(ValueError, match="n"):
        split_partial("3/2", -1)


def test_split_partial_exact_input_unchanged():
    # The documented examples, by hand: 3/2 in 2 steps is [4, 5, 6];
    # 5/1 in 2 steps is [1, 3, 5].
    assert split_partial("3/2", 2).harmonics == [4, 5, 6]
    assert split_partial("5/1", 2).harmonics == [1, 3, 5]


# --- TONOS-39: indigestibility --------------------------------------------

def test_indigestibility_refuses_a_non_integral_number():
    # 2.9 is not an integer; it must be refused, not truncated to 2.
    with pytest.raises(ValueError):
        indigestibility(2.9)


def test_indigestibility_still_accepts_integers():
    # xi(2) = 2 * (2-1)^2 / 2 = 1
    assert indigestibility(2) == pytest.approx(1.0)


# --- TONOS-42: ratio_to_cents ---------------------------------------------

def test_ratio_to_cents_refuses_zero():
    with pytest.raises(ValueError):
        ratio_to_cents(0)


def test_ratio_to_cents_refuses_a_negative_ratio():
    with pytest.raises(ValueError):
        ratio_to_cents(-2)


def test_ratio_to_cents_refuses_infinity():
    with pytest.raises(ValueError):
        ratio_to_cents(float("inf"))


def test_ratio_to_cents_is_not_rounded_by_default():
    expected = 1200 * math.log2(1.5)  # 701.9550008653874...
    assert abs(ratio_to_cents("3/2") - expected) < 1e-9


def test_ratio_to_cents_returns_a_python_float():
    assert type(ratio_to_cents("3/2")) is float


def test_ratio_to_cents_exact_ratio_beyond_float_range():
    # 10**400 / 3 overflows a float, but its size in cents is finite:
    # 1200 * (400 * log2(10) - log2(3)).
    expected = 1200 * (400 * math.log2(10) - math.log2(3))
    assert ratio_to_cents(Fraction(10**400, 3)) == pytest.approx(expected, rel=1e-12)


def test_ratio_to_cents_round_to_still_rounds_when_asked():
    assert ratio_to_cents("3/2", round_to=3) == 701.955


# --- TONOS-7: harmonic_distance -------------------------------------------

def test_harmonic_distance_of_a_long_chain_of_fifths():
    # log2(3**21 * 2**33) = 21 * log2(3) + 33
    expected = 21 * math.log2(3) + 33
    assert harmonic_distance(Fraction(3**21, 2**33)) == pytest.approx(expected, rel=1e-12)


def test_harmonic_distance_of_a_non_dyadic_float():
    # 1.2 names 6/5; log2(6 * 5) = log2(30)
    assert harmonic_distance(1.2) == pytest.approx(math.log2(30), rel=1e-12)


def test_harmonic_distance_exact_input_unchanged():
    # log2(3 * 2) = log2(6)
    assert harmonic_distance("3/2") == pytest.approx(math.log2(6), rel=1e-12)


# --- Review round 1 defects ---------------------------------------------------
# D1: a tiny positive float must not snap to the zero ratio.

def test_harmonic_distance_tiny_dyadic_float_is_exact():
    # 2**-30 is exactly 1/2**30, so its Tenney height is log2(1 * 2**30) = 30.
    assert harmonic_distance(2.0 ** -30) == 30.0


def test_harmonic_distance_tiny_decimal_float_reads_as_one_over_ten_million():
    # 1e-7 names 1/10**7; Tenney height log2(10**7).
    assert harmonic_distance(1e-7) == pytest.approx(math.log2(10 ** 7), abs=1e-12)


def test_split_partial_tiny_float_lands_on_the_ratio_not_on_zero():
    # 1e-7 names 1/10**7. p - q = -9999999, q * n = 2 * 10**7, gcd = 1, so
    # k = 2 * 10**7 and d = -9999999: [20000000, 10000001, 2].
    try:
        result = _call_with_alarm(split_partial, 1e-7, 2)
    except _Timeout:
        pytest.fail("split_partial(1e-7, 2) did not return within 2 s")
    assert result.harmonics == [20000000, 10000001, 2]
    assert Fraction(result.harmonics[-1], result.harmonics[0]) == Fraction(1, 10 ** 7)


# D2: numpy integer terms are read as Python ints.

def test_split_partial_numpy_int_gives_python_ints():
    import json
    import numpy as np
    result = split_partial(np.int64(3), 2)
    assert result.harmonics == [1, 2, 3]
    assert all(type(h) is int for h in result.harmonics)
    assert type(result.k) is int
    json.dumps(result.harmonics)


def test_split_partial_numpy_int_large_terms_do_not_wrap():
    # (2**61 + 1) / 2**61 in 8 steps: p - q = 1, q * n = 2**64, gcd = 1, so
    # k = 2**64 and d = 1; the last harmonic is 2**64 + 8.
    import numpy as np
    try:
        result = _call_with_alarm(
            split_partial, Fraction(np.int64(2 ** 61 + 1), np.int64(2 ** 61)), 8
        )
    except _Timeout:
        pytest.fail("split_partial on (2**61 + 1)/2**61 did not return within 2 s")
    assert result.k == 2 ** 64
    assert result.harmonics[-1] == 2 ** 64 + 8


def test_harmonic_distance_numpy_int_terms_do_not_wrap():
    # 3**15 * 2**42 > 2**63: log2 = 15 * log2(3) + 42.
    import numpy as np
    expected = 15 * math.log2(3) + 42
    got = harmonic_distance(Fraction(np.int64(3 ** 15), np.int64(2 ** 42)))
    assert got == pytest.approx(expected, abs=1e-9)


# D3: indigestibility takes whole numbers the way the house helper does.

@pytest.mark.parametrize("value", ["3", "6/2", Fraction(6, 2), 3.0])
def test_indigestibility_accepts_whole_values_written_other_ways(value):
    # indigestibility(3) = 2 * (1 * 2**2 / 3) = 8/3 by Barlow's formula.
    assert indigestibility(value) == pytest.approx(8 / 3, abs=1e-12)


def test_indigestibility_accepts_sympy_integer_valued_float():
    sympy = pytest.importorskip("sympy")
    assert indigestibility(sympy.Float(3.0)) == pytest.approx(8 / 3, abs=1e-12)


@pytest.mark.parametrize("value", ["2.9", "5/2", 2.9, float("nan"), float("inf"), "x"])
def test_indigestibility_refuses_non_whole_values(value):
    with pytest.raises(ValueError):
        indigestibility(value)


def test_indigestibility_refuses_sympy_non_whole_float():
    sympy = pytest.importorskip("sympy")
    with pytest.raises(ValueError):
        indigestibility(sympy.Float(2.9))
