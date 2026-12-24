"""``measure_partials``: a negative partial ``-n`` is the undertone ``1/n``.

``partial_to_fundamental`` reads a negative partial the same way, which gives
an independent check on the direction.
"""
from fractions import Fraction

import numpy as np
import pytest

from klotho.tonos.systems.harmonic_trees.algorithms import measure_partials


def test_an_undertone_is_a_positive_fraction_of_the_fundamental():
    assert measure_partials((2, -2, 3)) == (2, 0.5, 3)
    assert measure_partials((-1, -4)) == (1, 0.25)


def test_an_undertone_factor_divides_the_partials_below_it():
    # -2 over (1, 3): the 1st and 3rd partials of the octave below.
    assert measure_partials((2, (-2, (1, 3)))) == (2, 0.5, 1.5)
    assert measure_partials(((-2, (-2, 4)),)) == (0.25, 2.0)
    assert measure_partials(((3, ((-2, (5, -5)),)),)) == pytest.approx((7.5, 0.3))


def test_the_undertone_agrees_with_the_fundamental_it_implies():
    # The -3rd partial of f sounds at f/3, so the fundamental is 3 times it.
    assert measure_partials((-3,), 440.0)[0] * 3 == pytest.approx(440.0)


def test_overtones_are_unchanged():
    assert measure_partials((1, 2, (3, (1, 2)), Fraction(5, 2))) == (1, 2, 3, 6, Fraction(5, 2))
    assert measure_partials(()) == ()
    assert measure_partials((2,), 10) == (20,)
    assert measure_partials((np.int64(-2), 1.5)) == (0.5, 1.5)
    assert measure_partials((Fraction(-3, 2),)) == (Fraction(2, 3),)


@pytest.mark.parametrize("bad", [0, 0.0, float('nan'), Fraction(0)])
@pytest.mark.parametrize("nested", [False, True])
def test_a_partial_with_no_frequency_is_refused_by_name(bad, nested):
    spec = (2, (bad, (1, 3))) if nested else (2, bad, 3)
    with pytest.raises(ValueError) as info:
        measure_partials(spec)
    assert repr(bad) in str(info.value) and 'partial' in str(info.value)
