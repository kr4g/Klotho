"""Scale and Chord refuse only what they cannot reduce, and say why.

- Float degrees reduce in float arithmetic, so the ceiling on the size of an
  exact result does not apply to them.
- A float equave just above 1 is refused as too close to the unison, not as
  "not greater than 1".
- A 0 or negative degree in ratios mode is usually a cents list, so the
  message names ``interval_type='cents'``. A degree of infinity, which used
  to hang, and NaN, which was kept, get the same refusal.
"""
import math
import time
from fractions import Fraction as F

import numpy as np
import pytest

from klotho.tonos import Chord, RelativePitchCollection, Scale, Voicing


NARROW = F(10001, 10000)          # 0.173 cents


@pytest.mark.parametrize("cls", [Scale, Chord])
def test_float_degrees_reduce_by_a_narrow_equave(cls):
    # 4.0 is 13,863 steps of this equave from the unison. The exact remainder:
    k = math.floor(math.log(4) / math.log(10001 / 10000))
    remainder = float(4 / NARROW ** k)
    assert 1 <= remainder < NARROW
    t0 = time.perf_counter()
    degrees = cls([4.0], equave=NARROW).degrees
    assert time.perf_counter() - t0 < 5
    assert degrees[-1] == pytest.approx(remainder, rel=1e-9)


@pytest.mark.parametrize("cls", [Scale, Chord])
def test_one_float_degree_makes_the_whole_reduction_float(cls):
    degrees = cls([4, 1.00005], equave=NARROW).degrees
    assert all(isinstance(d, float) and 1 <= d < NARROW for d in degrees)


@pytest.mark.parametrize("cls", [Scale, Chord])
def test_exact_degrees_are_still_refused_before_they_grow_unprintable(cls):
    with pytest.raises(ValueError, match="too close to the unison"):
        cls([1, 4], equave=NARROW)


@pytest.mark.parametrize("cls", [Scale, Chord])
def test_float_degrees_are_still_bounded_in_time(cls):
    t0 = time.perf_counter()
    with pytest.raises(ValueError, match="too close to the unison") as info:
        cls([4.0], equave=F(10 ** 9 + 1, 10 ** 9))
    assert time.perf_counter() - t0 < 1
    assert 'digits)' not in str(info.value)   # no exact number is being built


MAKERS = [
    lambda e: Scale(['1/1', '3/2'], equave=e),
    lambda e: Chord(['1/1', '3/2'], equave=e),
    lambda e: Voicing(['1/1', '3/2'], equave=e),
    lambda e: RelativePitchCollection(['1/1', '3/2'], equave=e),
]


@pytest.mark.parametrize("make", MAKERS)
@pytest.mark.parametrize("equave", [1.0000000001, 1.0 + 2 ** -52, 1.0000004, np.float64(1.0000000001)])
def test_a_float_equave_just_above_one_is_told_it_is_too_narrow(make, equave):
    with pytest.raises(ValueError) as info:
        make(equave)
    msg = str(info.value)
    assert 'too close to the unison' in msg
    assert 'must be greater than 1' not in msg
    assert repr(equave) in msg and '1,000,000' in msg


@pytest.mark.parametrize("make", MAKERS)
@pytest.mark.parametrize("equave", [1.0, 0.5, 0.0, -2.0, 1 - 2 ** -53, 0.9999999999])
def test_a_float_equave_of_one_or_less_keeps_its_own_refusal(make, equave):
    with pytest.raises(ValueError, match='must be greater than 1'):
        make(equave)


@pytest.mark.parametrize("cls, name", [(Scale, 'Scale'), (Chord, 'Chord')])
@pytest.mark.parametrize("degrees, shown", [
    ([0, 200, 400], '0'), ([0.0, 200, 400], '0.0'), ([200, '0'], '0'),
    ([1, -200.5], '-200.5'), (['1/1', '-3/2'], '-3/2'),
    ([1.5, float('nan')], 'nan'), ([1, float('inf')], 'inf'),
])
def test_a_degree_no_ratio_can_have_points_at_cents(cls, name, degrees, shown):
    with pytest.raises(ValueError) as info:
        cls(degrees)
    msg = str(info.value)
    assert msg.startswith(name)
    assert "interval_type='cents'" in msg
    assert f"degree {shown}" in msg


def test_the_remedy_works():
    assert Scale([0, 200, 400], interval_type='cents').degrees == [0.0, 200.0, 400.0]
