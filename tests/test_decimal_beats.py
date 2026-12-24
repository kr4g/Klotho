"""A beat given as a decimal is the decimal that was written.

``beat=0.1`` used to be stored as 3602879701896397/36028797018963968, the binary
number nearest to 0.1, and printed so. A tenth is a tenth. A decimal with more than
six places is no note value anybody wrote on purpose (it is 1/3 after a division), so
it is refused, and the message shows the fraction to write.

Expected values are read off the decimals by hand.
"""
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest

from klotho.chronos import TemporalUnit as UT
from klotho.chronos.types import beat
from klotho.chronos.utils import beat_duration, metric_modulation, tempo_for_duration
from klotho.thetos import CompositionalUnit as UC

WRITTEN = [
    (0.1, Fraction(1, 10)), (0.3, Fraction(3, 10)), (0.25, Fraction(1, 4)),
    (0.0625, Fraction(1, 16)), (1.5, Fraction(3, 2)), (0.333333, Fraction(333333, 10 ** 6)),
    (np.float64(0.1), Fraction(1, 10)), (np.float32(0.1), Fraction(1, 10)),
    ('0.1', Fraction(1, 10)), (Decimal('0.1'), Fraction(1, 10)), (1e-06, Fraction(1, 10 ** 6)),
    (2.0, Fraction(2)), (beat(0.1), Fraction(1, 10)), (beat('1/3'), Fraction(1, 3)),
]


@pytest.mark.parametrize('unit', [UT, UC])
@pytest.mark.parametrize('beat, meant', WRITTEN)
def test_a_unit_keeps_the_decimal_as_written(unit, beat, meant):
    assert unit(tempus='4/4', beat=beat, bpm=60).beat == meant


@pytest.mark.parametrize('beat, fraction', [
    (1 / 3, '1/3'), (2 / 3, '2/3'), (1 / 7, '1/7'), (0.3333333, '1/3'), ('0.3333333', '1/3'), (1 / 12, '1/12'),
    (1 / 1024, '1/1024'), (1 / 128, '1/128'), (beat(1 / 3), '1/3'),
])
def test_more_than_six_places_are_refused_with_the_fraction(beat, fraction):
    with pytest.raises(ValueError, match=rf"beat='{fraction}'") as refusal:
        UT(tempus='4/4', beat=beat, bpm=60)
    assert refusal.type is ValueError


@pytest.mark.parametrize('beat, fraction', [(-0.25, '1/4'), (-0.1, '1/10'), (-0.0007, '7/10000'), ('-1/8', '1/8')])
def test_a_negative_beat_is_refused_with_the_fraction(beat, fraction):
    with pytest.raises(ValueError, match=rf"beat='{fraction}'"):
        UT(tempus='4/4', beat=beat, bpm=60)


@pytest.mark.parametrize('beat', [0, 0.0, '0', '0/4'])
def test_a_zero_beat_is_refused_with_an_example(beat):
    with pytest.raises(ValueError, match="beat='1/4'"):
        UT(tempus='4/4', beat=beat, bpm=60)


@pytest.mark.parametrize('beat', [float('nan'), float('inf'), 'a'])
def test_what_is_no_number_is_still_refused_as_such(beat):
    with pytest.raises(ValueError, match='note value'):
        UT(tempus='4/4', beat=beat, bpm=60)


def test_the_tempo_helpers_read_a_beat_the_same_way():
    # A beat of 1/10 at 60: a whole note is ten beats, ten seconds.
    assert beat_duration('1/1', 60, 0.1) == 10.0
    # 60 beats of 1/10 in a minute are 30 beats of 1/5.
    assert metric_modulation(60, 0.1, 0.2) == 30.0
    # A whole note of ten beats in ten seconds is 60 beats a minute.
    assert tempo_for_duration('1/1', 0.1, 10) == 60.0
    for call in (lambda: beat_duration('1/4', 60, 1 / 3), lambda: metric_modulation(60, 1 / 3, '1/4'),
                 lambda: metric_modulation(60, '1/4', 1 / 3), lambda: tempo_for_duration('1/1', 1 / 3, 4)):
        with pytest.raises(ValueError, match="'1/3'"):
            call()


@pytest.mark.parametrize('wrong, fraction', [(-0.25, '1/4'), (0, '1/4'), ('-1/8', '1/8')])
def test_the_tempo_helpers_refuse_what_is_not_positive(wrong, fraction):
    for call in (lambda: beat_duration('1/4', 60, wrong), lambda: metric_modulation(60, wrong, '1/4'),
                 lambda: metric_modulation(60, '1/4', wrong), lambda: tempo_for_duration('1/1', wrong, 4)):
        with pytest.raises(ValueError, match=f"='{fraction}'"):
            call()


def test_a_short_float32_does_not_let_a_long_decimal_through():
    assert beat_duration('1/1', 60, np.float32(0.1)) == 10.0
    with pytest.raises(ValueError, match='six decimal places'):
        beat_duration('1/1', 60, 0.10000000149011612)
