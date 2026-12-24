"""A ``Contour`` holds whole scale-degree numbers and does not cut off a fraction.

``Contour([1.5, 2.9])`` used to become ``Contour([1, 2])`` with no message.
"""
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest

from klotho.tonos import Contour
from klotho.topos import Pattern


@pytest.mark.parametrize("values, shown", [
    ([1.5, 2.9], '1.5'),
    ([0, -0.5], '-0.5'),
    ([0, Fraction(7, 2)], 'Fraction(7, 2)'),
    ([0, Decimal('2.5')], "Decimal('2.5')"),
    (np.array([1.0, 2.25], dtype=np.float32), '2.25'),
    ([[0, 1], [2, 3.5]], '3.5'),
    ([0, float('nan')], 'nan'),
    ([0, float('inf')], 'inf'),
    ([0, '2.5'], '2.5'),
    (1.5, '1.5'),
])
def test_a_value_that_is_not_whole_is_refused_and_named(values, shown):
    with pytest.raises(ValueError, match="whole") as info:
        Contour(values)
    assert shown in str(info.value)


@pytest.mark.parametrize("huge", [1e300, 2 ** 70, 2 ** 63])
def test_a_value_too_large_for_the_array_is_refused(huge):
    with pytest.raises(ValueError, match="too large"):
        Contour([0, huge])


@pytest.mark.parametrize("values", [None, [None], [1j], [object()]])
def test_a_value_that_is_not_a_number_is_a_type_error(values):
    with pytest.raises(TypeError):
        Contour(values)


@pytest.mark.parametrize("values, expected", [
    ([1.0, -2.0], [1, -2]),
    ([Fraction(4, 2), Decimal('3')], [2, 3]),
    (np.array([1.0, 2.0], dtype=np.float32), [1, 2]),
    (np.array([1, 2], dtype=np.uint8), [1, 2]),
    ([np.int64(3), 4], [3, 4]),
    ([True, False], [1, 0]),
    (['1', '-2'], [1, -2]),
    ([[1, 2], [3, 4]], [1, 2, 3, 4]),
    ([], []),
    ((), []),
    (5, [5]),
    (range(3), [0, 1, 2]),
    ([2 ** 63 - 1, -2 ** 63], [2 ** 63 - 1, -2 ** 63]),
])
def test_whole_values_in_any_spelling_are_kept(values, expected):
    c = Contour(values)
    assert c.values == expected
    assert c.to_numpy().dtype == np.asarray([0]).dtype


def test_a_pattern_of_whole_degrees_still_materialises():
    assert Contour(Pattern([0, [1, 2]])).values == [0, 1, 0, 2]
    with pytest.raises(ValueError, match="whole"):
        Contour(Pattern([0, 1.5]))


@pytest.mark.parametrize("op", [
    lambda c: c + 1.5, lambda c: 1.5 + c, lambda c: c - 0.5, lambda c: 0.5 - c,
    lambda c: c + [0.5, 1], lambda c: [0.5, 1] + c, lambda c: c - (0.5, 1),
    lambda c: c * [1.5, 1], lambda c: c / [1.5, 1], lambda c: c // [1.5, 1],
    lambda c: c // 1.5, lambda c: c % 1.5, lambda c: c % 0.5,
    lambda c: Contour.outer(c, [0.5]), lambda c: Contour.outer([0.5], c),
    lambda c: c.invert(0.25), lambda c: c.normalized(0.5), lambda c: c.zeroed(0.5),
])
def test_a_fractional_operand_is_refused_not_cut_off(op):
    with pytest.raises(ValueError, match="whole"):
        op(Contour([2, 5]))


def test_arithmetic_that_means_something_is_unchanged():
    c = Contour([2, 5])
    assert (c + 1.0).values == [3, 6]
    assert (c + np.int64(1)).values == [3, 6]
    assert (3 - c).values == [1, -2]
    assert (c + [1, 2]).values == [3, 7]
    assert Contour.outer([0, 1], [10, 20]).values == [10, 20, 11, 21]
    # Scaling and dividing cut toward zero, as they are defined to.
    assert (c * 1.5).values == [3, 7]
    assert (c / 2).values == [1, 2]
    # An axis halfway between two degrees maps whole degrees to whole degrees.
    assert c.invert(0.5).values == [-1, -4]
