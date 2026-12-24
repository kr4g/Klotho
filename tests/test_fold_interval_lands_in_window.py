"""``fold_interval`` reflects until the interval lies inside its window.

The expected values are worked by hand: each reflection about a bound ``b``
sends ``x`` to ``b*b/x``. ``_by_hand`` repeats that rule one reflection at a
time, as an independent check on the counted version.
"""
from fractions import Fraction as F

import numpy as np
import pytest

from klotho.tonos import fold_interval


def _by_hand(x, lo, hi):
    x, lo, hi = F(x), F(lo), F(hi)
    while not lo <= x <= hi:
        x = hi * hi / x if x > hi else lo * lo / x
    return x


@pytest.mark.parametrize("interval, lower, upper, expected", [
    (100, 1, 2, F(25, 16)),          # 1/25, 25, 4/25, 25/4, 16/25, 25/16
    (F(1, 100), 1, 2, F(25, 16)),    # 100, then as above
    ('5', 1, 2, F(5, 4)),            # 4/5, 5/4
    (5, 1, 3, F(9, 5)),              # one reflection
    (F(7, 2), 1, 2, F(8, 7)),        # one reflection
    (F(2, 3), 1, 2, F(3, 2)),        # one reflection, from below
    (20, F(1, 2), F(3, 2), F(81, 80)),  # 9/80, 20/9, 81/80
])
def test_hand_worked_folds(interval, lower, upper, expected):
    assert fold_interval(interval, lower, upper) == expected


@pytest.mark.parametrize("window", [(1, 2), (F(4, 5), F(5, 4)), (1, 3), (F(1, 3), F(2, 5)), (5, 7)])
def test_every_fold_lands_in_the_window_and_matches_the_reflections(window):
    lo, hi = window
    for p in range(1, 40):
        for q in (1, 2, 3, 7, 16, 81):
            got = fold_interval(F(p, q), lo, hi)
            assert lo <= got <= hi
            assert got == _by_hand(F(p, q), lo, hi)


def test_inside_and_on_the_bounds_is_unchanged():
    for x in (1, F(3, 2), 2):
        assert fold_interval(x, 1, 2) == x


def test_a_point_on_a_far_mirror_image_of_a_bound_lands_on_a_bound():
    # Powers of 2 map onto the bounds of [1, 2]: even powers to 1, odd to 2.
    assert [fold_interval(F(2) ** k, 1, 2) for k in range(-3, 5)] == [2, 1, 2, 1, 2, 1, 2, 1]


def test_numpy_inputs_and_a_float_stay_exact():
    assert fold_interval(np.int64(100), 1, 2) == F(25, 16)
    assert fold_interval(np.float32(5.0), 1, 2) == F(5, 4)
    assert fold_interval(5.0, 1.0, 2.0) == F(5, 4)


def test_a_huge_interval_in_a_narrow_window_answers_or_refuses_at_once():
    assert 1 <= fold_interval(F(10) ** 300, 1, F(9, 8)) <= F(9, 8)
    with pytest.raises(ValueError, match="fold_interval.*window"):
        fold_interval(F(10) ** 300, 1, 1 + F(1, 10 ** 9))


@pytest.mark.parametrize("bad", [0, -3, F(-1, 2)])
def test_a_non_positive_interval_is_refused_by_name(bad):
    with pytest.raises(ValueError, match="interval.*positive"):
        fold_interval(bad, 1, 2)


@pytest.mark.parametrize("lower, upper, name", [
    (0, 2, "lower_thresh"), (-1, 2, "lower_thresh"),
    (2, 1, "upper_thresh"), (2, 2, "upper_thresh"),
])
def test_a_window_that_holds_nothing_to_fold_into_is_refused(lower, upper, name):
    with pytest.raises(ValueError, match=name):
        fold_interval(3, lower, upper)
