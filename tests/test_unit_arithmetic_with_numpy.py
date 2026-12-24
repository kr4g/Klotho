"""Typed units (cents, hertz, seconds, beats ...) under numpy functions."""
from fractions import Fraction as F
import warnings

import numpy as np
import pytest

from klotho.types import (
    Unit, amplitude, beat, bpm, cent, decibel, frequency, metric_duration,
    metric_onset, midi, midicent, partial, ratio, real_duration, real_onset,
    seconds, velocity)


# ------------------------------------------------------------- np.asarray

@pytest.mark.parametrize('unit, dtype, expected', [
    (cent(700), float, 700.0), (ratio('3/2'), float, 1.5),
    (frequency(440), np.float32, 440.0), (beat('1/4'), 'f8', 0.25),
])
def test_a_unit_coerces_to_a_dtype(unit, dtype, expected):
    out = np.asarray(unit, dtype=dtype)
    assert out.dtype == np.dtype(dtype) and out == expected


def test_array_and_asarray_copy_as_numpy_asks():
    u = cent([1, 2])
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        copied = np.array(u)
        assert np.asarray(u).tolist() == [1, 2]
        assert np.array([cent(1), cent(2)], dtype=float).tolist() == [1.0, 2.0]
    copied[0] = 99
    assert u.magnitude.tolist() == [1, 2]
    assert u.__array__(copy=True) is not u.magnitude


# ------------------------------------------------------------ mixed units

@pytest.mark.parametrize('a, b', [
    (cent(700), ratio('3/2')), (ratio('3/2'), cent(700)),
    (seconds(2.0), beat('1/4')), (frequency(440), cent(100)),
    (midi(60), midicent(6000)), (amplitude(0.5), decibel(-6)),
    (bpm(60), frequency(1)), (beat('1/4'), metric_duration('1/4')),
    # the three that show no symbol are still three different things
    (velocity(64), ratio(2)), (partial(3), ratio(3)),
])
@pytest.mark.parametrize('ufunc', [np.add, np.subtract, np.maximum,
                                   np.equal, np.less])
def test_two_units_do_not_combine(ufunc, a, b):
    with pytest.raises(TypeError) as e:
        ufunc(a, b)
    said = str(e.value)
    assert a.unit_type in said and b.unit_type in said
    assert '.magnitude' in said
    # the remedy it names works
    ufunc(np.asarray(a, dtype=float), np.asarray(b, dtype=float))


def test_the_third_operand_is_looked_at_too():
    with pytest.raises(TypeError, match='seconds'):
        np.clip(cent(5), cent(0), seconds(3))


@pytest.mark.parametrize('a, b, kind, total', [
    (cent(700), cent(2), 'cent', 702),
    (cent(700), 2, 'cent', 702),
    (2, cent(700), 'cent', 702),
    (np.array([1, 2]), cent(700), 'cent', [701, 702]),
    (ratio('3/2'), F(1, 2), 'ratio', 2),
    # onset + duration = the end of the note: one unit, two names
    (real_onset(2.0), real_duration(1.5), 'real_onset', 3.5),
    (metric_onset('1/4'), metric_duration('1/8'), 'metric_onset', F(3, 8)),
])
def test_one_unit_combines_and_stays(a, b, kind, total):
    out = np.add(a, b)
    assert isinstance(out, Unit) and out.unit_type == kind
    assert np.all(out.magnitude == total)


def test_a_frequency_times_a_ratio_is_a_frequency():
    fifth = 660.0
    for out in (np.multiply(frequency(440), ratio('3/2')),
                np.multiply(ratio('3/2'), frequency(440)),
                np.divide(frequency(990), ratio('3/2')),
                np.multiply(frequency(220), partial(3))):
        assert out.unit_type == 'frequency' and float(out) == fifth
    # and is one the conversions can read: a fifth above A4 is E5
    assert np.multiply(frequency(440), ratio('3/2')).midi.magnitude == \
        pytest.approx(76.01955, abs=1e-5)
    for wrong in ((np.divide, ratio('3/2'), frequency(440)),
                  (np.add, frequency(440), ratio('3/2')),
                  (np.multiply, seconds(2), ratio('3/2'))):
        with pytest.raises(TypeError, match='cannot combine'):
            wrong[0](*wrong[1:])


# ------------------------------------------------------------ comparisons

@pytest.mark.parametrize('ufunc, a, b, expected', [
    (np.equal, cent(700), cent(700), True),
    (np.equal, cent(700), 701, False),
    (np.not_equal, cent(700), 701, True),
    (np.equal, ratio('3/2'), F(3, 2), True),
    (np.greater, ratio('3/2'), 2, False),
    (np.less_equal, real_onset(1.0), real_duration(2.0), True),
    (np.less, cent([1, 2]), 2, [True, False]),
    (np.equal, ratio(['3/2', 2]), 2, [False, True]),
])
def test_a_comparison_is_a_plain_boolean(ufunc, a, b, expected):
    out = ufunc(a, b)
    assert not isinstance(out, Unit)
    assert np.asarray(out).dtype == bool
    assert np.array_equal(out, expected)


def test_a_question_about_one_unit_is_a_plain_boolean():
    out = np.isnan(cent([1.0, float('nan')]))
    assert not isinstance(out, Unit) and out.tolist() == [False, True]


# ----------------------------------------------- the rest of the protocol

def test_reductions_and_outer_products():
    assert float(np.sum(cent([1, 2, 4]))) == 7
    assert np.sum(cent([1, 2, 4])).unit_type == 'cent'
    assert float(np.max(cent([1, 4, 2]))) == 4
    assert np.add.accumulate(cent([1, 2, 4])).magnitude.tolist() == [1, 3, 7]
    # outer used to be answered with the elementwise sum
    assert np.add.outer(cent([1, 2]), cent([10, 20])).magnitude.tolist() == [
        [11, 21], [12, 22]]


def test_two_results_are_two_units():
    q, r = np.divmod(cent(700), 200)
    assert (float(q), float(r)) == (3, 100)


def test_out_is_filled_and_returned():
    x = np.array([1.0, 2.0])
    same = x
    x += cent(1)
    assert x is same and x.tolist() == [2.0, 3.0]
    u = cent([0.0, 0.0])
    assert np.add(cent([1.0, 2.0]), 1, out=u) is u
    assert u.magnitude.tolist() == [2.0, 3.0]


def test_a_unit_of_your_own():
    u = np.add(Unit([1, 2], 'steps', 'st'), 1)
    assert (u.unit_type, u.unit_symbol) == ('steps', 'st')
    assert str(u[0]) == '2 st'


def test_a_unit_named_as_output_or_starting_value_is_checked_too():
    with pytest.raises(TypeError, match='add cannot combine cent'):
        np.add(cent([1.0, 2.0]), 1, out=frequency([0.0, 0.0]))
    with pytest.raises(TypeError, match='maximum cannot combine cent'):
        np.max(cent([1, 2]), initial=ratio(5))
    assert float(np.max(cent([1, 2]), initial=cent(5))) == 5
    target = cent([0.0, 0.0])
    np.add(cent([1.0, 2.0]), 1, out=target)
    assert list(target.magnitude) == [2, 3]


def test_frequencies_times_ratios_element_by_element():
    fifths = np.multiply(frequency([100, 200]), ratio(['3/2', '5/4']))
    assert fifths.unit_type == 'frequency' and fifths.magnitude.dtype == float
    assert list(fifths.magnitude) == [150, 250]


def test_the_level_converters_look_at_the_unit():
    from klotho.dynatos.dynamics import ampdb, dbamp
    from klotho.dynatos.types import amplitude, decibel
    assert ampdb(amplitude(0.1)) == pytest.approx(-20) and dbamp(decibel(-20)) == pytest.approx(0.1)
    with pytest.raises(TypeError, match='dbamp converts decibel; got amplitude'):
        dbamp(amplitude(0.5))
    with pytest.raises(TypeError, match='ampdb converts amplitude; got frequency'):
        ampdb(frequency(440))


def test_the_output_of_a_frequency_times_a_ratio_is_checked_too():
    with pytest.raises(TypeError, match='multiply cannot combine frequency'):
        np.multiply(frequency(440.), ratio('3/2'), out=cent(0.))
    target = frequency(0.)
    np.multiply(frequency(440.), ratio('3/2'), out=target)
    assert float(target) == 660
