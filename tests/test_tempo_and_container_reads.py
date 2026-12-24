"""A unit refuses a tempo nobody can play, and containers count and date what
they really hold.

Docket: AUD-17, SWX-9 (negative beat/bpm), TEMPO-6, WARN-7, CAND-77 (bpm that is
no number), AUD-18 (nested ``size``), BT-6 / BT-13 (``onsets`` of a shifted
sequence). Durations are worked by hand: a 4/4 bar at bpm 60 lasts 4 s.
"""

from fractions import Fraction

import numpy as np
import pytest

from klotho.chronos import TemporalBlock as BT, TemporalUnit as UT, TemporalUnitSequence as UTS
from klotho.thetos import CompositionalUnit as UC


def _ut(tempus='4/4', prolatio=(1, 1, 1, 1), bpm=60):
    return UT(tempus=tempus, prolatio=prolatio, beat='1/4', bpm=bpm)


# --- tempo -------------------------------------------------------------------

@pytest.mark.parametrize('cls', [UT, UC])
@pytest.mark.parametrize('bpm', [-60, -0.5, 0, 0.0, '-60', '0', float('nan'), float('inf'), 'fast', ''])
def test_an_unplayable_bpm_is_refused_by_name(cls, bpm):
    with pytest.raises(ValueError, match='bpm'):
        cls(tempus='4/4', prolatio=(1, 1), bpm=bpm)


@pytest.mark.parametrize('bpm', [True, (60, 90), [60], lambda: 60, 60 + 1j])
def test_a_bpm_that_is_not_a_number_is_refused_by_name(bpm):
    with pytest.raises(TypeError, match='bpm'):
        UT(tempus='4/4', prolatio=(1, 1), bpm=bpm)


@pytest.mark.parametrize('bpm, seconds', [
    ('120', 2.0), (' 120 ', 2.0), ('90.5', 240 / 90.5), (Fraction(120), 2.0),
    (np.int64(120), 2.0), (np.float32(120), 2.0), (120.0, 2.0),
])
def test_every_spelling_of_a_number_is_a_tempo(bpm, seconds):
    assert _ut(bpm=bpm).duration == pytest.approx(seconds)


def test_a_numeric_string_is_stored_as_the_number():
    assert _ut(bpm='120').bpm == 120 and type(_ut(bpm='120').bpm) is int


@pytest.mark.parametrize('beat', ['-1/4', Fraction(-1, 4), -1])
def test_a_negative_beat_is_refused(beat):
    with pytest.raises(ValueError, match='beat must be positive'):
        UT(tempus='4/4', prolatio=(1, 1), beat=beat)


@pytest.mark.parametrize('beat', [True, float('nan'), float('inf'), 'x', (1, 4), '1/0'])
def test_a_beat_that_is_no_note_value_is_refused_by_name(beat):
    with pytest.raises((TypeError, ValueError), match='beat must be a note value'):
        UT(tempus='4/4', prolatio=(1, 1), beat=beat)


def test_the_typed_tempo_unit_is_a_tempo():
    from klotho.chronos import bpm
    assert _ut(bpm=bpm(120)).duration == 2.0
    with pytest.raises(ValueError, match='bpm must be positive'):
        _ut(bpm=bpm(-120))


@pytest.mark.parametrize('factor', [0, -1, float('nan')])
def test_scaling_a_tempo_by_a_non_positive_factor_changes_nothing(factor):
    seq = UTS([_ut(), _ut()])
    with pytest.raises(ValueError, match='positive'):
        seq._scale_bpm(factor)
    assert seq.durations == (4.0, 4.0)


# --- size --------------------------------------------------------------------

def test_size_counts_events_through_nested_members():
    inner = UTS([_ut(), _ut(), _ut()])                       # 12 events
    block = BT([_ut(prolatio=(1, 1)), _ut()], sort_rows=False)   # 2 + 4
    assert inner.size == 12
    assert UTS([inner]).size == 12
    assert block.size == 6
    assert UTS([inner, block, _ut()]).size == 12 + 6 + 4
    assert BT([UTS([inner]), block], sort_rows=False).size == 18
    assert UTS([inner, block]).size == len(UTS([inner, block]).events)
    assert UTS().size == 0


def test_size_counts_a_tied_group_once_and_a_rest():
    # 1, tied 1 | rest | 1  ->  three events
    assert UTS([_ut(prolatio=(1, 1.0, -1, 1))]).size == 3


# --- onsets ------------------------------------------------------------------

def test_a_shifted_sequence_dates_its_members_absolutely():
    # Right-aligned under a 16 s row, an 8 s sequence starts at 8 s.
    long = UTS([_ut()] * 4)
    block = BT([long, UTS([_ut(), _ut()])], axis=1, sort_rows=False)
    row = block[1]
    assert row.start == 8.0
    assert row.onsets == (8.0, 12.0) == tuple(member.start for member in row.seq)
    assert min(row.events['start']) == 8.0


def test_an_unplaced_sequence_still_starts_at_zero():
    assert UTS([_ut(), _ut(bpm=120), _ut()]).onsets == (0.0, 4.0, 6.0)
