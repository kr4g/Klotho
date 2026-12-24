"""``Scale.n_edo(12, 2)`` is twelve equal divisions of the octave.

``n_edo`` has no ``interval_type`` to say what a bare number means, and it used to
read it as cents: ``n_edo(12, 2)`` divided two cents into twelve. As on the other
surfaces without that selector, a bare number is now a ratio. A typed interval says
its own unit. A bare number above 64 (six octaves) was meant as cents and is refused.

Expected values: an octave is 1200 cents; the tritave is 1200 * log2(3) = 1901.955.
"""
from fractions import Fraction

import pytest

from klotho.tonos import Scale, cent
from klotho.tonos.types import ratio

TRITAVE = 1901.9550008653874


@pytest.mark.parametrize('octave', [2, 2.0, '2/1', '2', Fraction(2, 1), ratio(2), cent(1200)])
def test_every_spelling_of_the_octave_divides_the_octave(octave):
    scale = Scale.n_edo(12, octave)
    assert scale.degrees == pytest.approx([i * 100.0 for i in range(12)])
    assert scale.equave == pytest.approx(1200.0)


@pytest.mark.parametrize('tritave', [3, 3.0, '3/1', Fraction(3, 1), ratio(3), cent(TRITAVE)])
def test_every_spelling_of_the_tritave_divides_the_tritave(tritave):
    scale = Scale.n_edo(13, equave=tritave)
    assert scale.degrees[1] == pytest.approx(TRITAVE / 13)
    assert scale.equave == pytest.approx(TRITAVE)
    assert len(scale.degrees) == 13


def test_the_default_is_exact():
    scale = Scale.n_edo(12)
    assert scale.equave == 1200.0
    assert scale.degrees == [i * 100.0 for i in range(12)]


@pytest.mark.parametrize('cents', [1200, 1200.0, 1901.955, 65])
def test_a_bare_number_above_64_is_refused_with_the_cents_spelling(cents):
    with pytest.raises(ValueError, match=rf'cent\({cents}\)'):
        Scale.n_edo(12, cents)


def test_64_itself_is_a_ratio():
    assert Scale.n_edo(12, 64).equave == pytest.approx(7200.0)


@pytest.mark.parametrize('bad', [1, 0.5, 0, -2, cent(0), cent(-5), 'x'])
def test_an_equave_that_spans_nothing_is_refused(bad):
    with pytest.raises(ValueError):
        Scale.n_edo(12, bad)


@pytest.mark.parametrize('written_as_ratio', [ratio(128), '128/1', Fraction(128)])
def test_what_is_written_as_a_ratio_is_never_taken_for_cents(written_as_ratio):
    assert Scale.n_edo(12, written_as_ratio).equave == pytest.approx(8400.0)
