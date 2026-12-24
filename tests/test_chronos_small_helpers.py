"""Onsets, beat durations, clock spellings and the type of a one-event unit."""
from fractions import Fraction

import numpy as np
import pytest

from klotho.chronos import Meas, TemporalUnit, TemporalUnitSequence
from klotho.chronos.temporal_units.algorithms import (
    flatten, fuse, modulate_tempo, modulate_tempus,
)
from klotho.chronos.utils import (
    beat_duration, calc_onsets, hmsms_to_seconds, seconds_to_hmsf,
    seconds_to_hmsms,
)
from klotho.chronos.types import bpm as bpm_unit


# ----------------------------------------------------------------- calc_onsets

@pytest.mark.parametrize('empty', [(), [], np.array([]), iter(())])
def test_no_durations_have_no_onsets(empty):
    assert calc_onsets(empty) == ()


def test_one_onset_for_each_duration():
    assert calc_onsets((3,)) == (0,)
    assert calc_onsets((Fraction(1, 4), -1, 2)) == (0, Fraction(1, 4), Fraction(5, 4))
    assert calc_onsets(iter((1, 2, 3))) == (0, 1, 3)


def test_an_empty_sequence_agrees_with_itself():
    seq = TemporalUnitSequence([])
    assert len(seq) == 0
    assert seq.durations == () and seq.onsets == ()


# --------------------------------------------------------------- beat_duration

@pytest.mark.parametrize('bpm, exc, word', [
    (0, ValueError, 'bpm cannot be zero'), ('0', ValueError, 'bpm cannot be zero'),
    (0.0, ValueError, 'bpm cannot be zero'),
    (-60, ValueError, 'bpm must be positive'),
    (float('nan'), ValueError, 'bpm must be positive and finite'),
    (float('inf'), ValueError, 'bpm must be positive and finite'),
    ('fast', ValueError, "bpm must be a number.*'fast'"),
    (None, TypeError, 'bpm must be a number'),
    (True, TypeError, 'bpm must be a number'),
])
def test_beat_duration_names_a_bpm_it_refuses(bpm, exc, word):
    with pytest.raises(exc, match=word):
        beat_duration('1/4', bpm)


def test_beat_duration_does_not_advise_omitting_a_required_argument():
    with pytest.raises(ValueError) as e:
        beat_duration('1/4', 0)
    assert 'Omit' not in str(e.value)
    with pytest.raises(ValueError, match='Omit bpm'):
        TemporalUnit(bpm=0)


@pytest.mark.parametrize('beat_ratio', [0, '0/1', Fraction(0), -0.25, '-1/4'])
def test_beat_duration_names_a_beat_ratio_it_refuses(beat_ratio):
    with pytest.raises(ValueError, match='beat_ratio must be a positive'):
        beat_duration('1/4', 60, beat_ratio)


@pytest.mark.parametrize('bpm', [
    120, 120.0, '120', Fraction(120), np.int64(120), np.float32(120),
    bpm_unit(120)])
def test_beat_duration_reads_every_spelling_of_a_tempo(bpm):
    assert float(beat_duration('1/4', bpm)) == 0.5


def test_beat_duration_keeps_a_zero_or_negative_ratio():
    assert beat_duration(0, 60) == 0          # an onset at the start
    assert beat_duration('-1/4', 60) == -1    # a rest is written negative
    assert beat_duration(Meas('3/4'), 60, Meas('1/8')) == 6


# ------------------------------------------------------------- clock spellings

@pytest.mark.parametrize('seconds, text, parts', [
    (2.4, '02s:400ms', (0, 0, 2, 400)),
    (1.005, '01s:005ms', (0, 0, 1, 5)),
    (0, '00s:000ms', (0, 0, 0, 0)),
    (0.0004, '00s:000ms', (0, 0, 0, 0)),
    (59.9996, '01m:00s:000ms', (0, 1, 0, 0)),
    (3599.9996, '1h:00m:00s:000ms', (1, 0, 0, 0)),
    (3661.5, '1h:01m:01s:500ms', (1, 1, 1, 500)),
    (np.float32(2.4), '02s:400ms', (0, 0, 2, 400)),
    (Fraction(12, 5), '02s:400ms', (0, 0, 2, 400)),
    (100 * 3600, '100h:00m:00s:000ms', (100, 0, 0, 0)),
])
def test_seconds_to_hmsms_gives_the_nearest_millisecond(seconds, text, parts):
    assert seconds_to_hmsms(seconds) == text
    assert seconds_to_hmsms(seconds, as_string=False) == parts


def test_every_whole_millisecond_comes_back():
    for ms in range(0, 200000, 7):
        parts = seconds_to_hmsms(ms / 1000, as_string=False)
        assert parts == (0, ms // 60000, ms // 1000 % 60, ms % 1000)


@pytest.mark.parametrize('seconds, text', [
    (-2.4, '-02s:400ms'), (-3661.5, '-1h:01m:01s:500ms'), (-0.0001, '00s:000ms')])
def test_a_negative_time_is_written_with_a_sign(seconds, text):
    assert seconds_to_hmsms(seconds) == text
    back = hmsms_to_seconds(*seconds_to_hmsms(seconds, as_string=False))
    assert back == pytest.approx(seconds, abs=5e-4)


def test_a_unit_prints_the_duration_it_has():
    # 3 eighths at a quarter = 37.5: 1.5 beats of 1.6 s = 2.4 s
    assert '(02s:400ms)' in str(TemporalUnit(tempus='3/8', beat='1/4', bpm=37.5))


@pytest.mark.parametrize('seconds, fps, parts', [
    (2.4, 30, (0, 0, 2, 12)), (2.4, 25, (0, 0, 2, 10)),
    (2.399, 30, (0, 0, 2, 11)), (59.99, 30, (0, 0, 59, 29)),
    (59.999999999, 30, (0, 1, 0, 0)), (3661.5, 30, (1, 1, 1, 15)),
    (0, 24, (0, 0, 0, 0)), (1.999, 29.97, (0, 0, 1, 29)),
])
def test_seconds_to_hmsf_gives_the_frame_that_is_on(seconds, fps, parts):
    assert seconds_to_hmsf(seconds, fps, as_string=False) == parts


def test_every_frame_line_comes_back():
    for fps in (24, 25, 30, 60):
        for n in range(3000):
            assert seconds_to_hmsf(n / fps, fps, as_string=False) == (
                0, n // fps // 60, n // fps % 60, n % fps)


# ------------------------------------------------------------ prolatio refusals

@pytest.mark.parametrize('text', ['x..x..x.', 's', '', 'subdivision'])
def test_a_prolatio_string_that_is_none_is_told_the_valid_ones(text):
    with pytest.raises(ValueError) as e:
        TemporalUnit(prolatio=text)
    message = str(e.value)
    for word in ('prolatio', "'d'", "'r'", "'p'", 'tuple', repr(text)):
        assert word in message


def test_a_prolatio_list_is_told_to_be_a_tuple_and_not_offered_s():
    with pytest.raises(ValueError, match=r'prolatio must be a tuple') as e:
        TemporalUnit(prolatio=[1, 1, 1])
    assert 'tuple(x)' in str(e.value) and "'s'" not in str(e.value)


def test_the_step_pattern_in_the_message_is_accepted():
    ut = TemporalUnit(prolatio=(1, -1, -1, 1))
    assert [d > 0 for d in ut.durations] == [True, False, False, True]


# ---------------------------------------------------- the type of a rebuilt unit

REBUILD = {
    'modulate_tempo': lambda u: modulate_tempo(u, '1/4', 30),
    'modulate_tempus': lambda u: modulate_tempus(u, 1, '3/4'),
    'flatten': flatten,
    'fuse of one': fuse,
    'scaled': lambda u: u * Fraction(1, 2),
    'constructor': lambda u: TemporalUnit(prolatio=u.prolationis),
}


@pytest.mark.parametrize('name', REBUILD)
@pytest.mark.parametrize('kind, label', [('r', 'REST'), ('d', 'DURATION')])
def test_one_rest_and_one_note_keep_their_type(name, kind, label):
    out = REBUILD[name](TemporalUnit(tempus='4/4', prolatio=kind))
    assert out.type.name == label


@pytest.mark.parametrize('prolatio, label', [
    ((-3,), 'REST'), ((np.int64(-1),), 'REST'), ((5,), 'DURATION'),
    ((-1, -1), 'SUBDIVISION'), ((1, 1), 'SUBDIVISION'), ((1.0,), 'SUBDIVISION'),
    (((4, (1, 1)),), 'SUBDIVISION'), (((-4, (1, 1)),), 'SUBDIVISION'),
])
def test_the_type_of_a_tuple(prolatio, label):
    assert TemporalUnit(tempus='4/4', prolatio=prolatio).type.name == label


@pytest.mark.parametrize('start, edit, name', [
    ((1,), lambda u: u.subdivide(u._rt.leaf_nodes[0], (1, 1, 1)), 'SUBDIVISION'),
    ('d', lambda u: u.subdivide(u._rt.leaf_nodes[0], (1, 1)), 'SUBDIVISION'),
    ((1,), lambda u: u.make_rest(u._rt.leaf_nodes[0]), 'REST'),
    ('r', lambda u: u.make_sounding(u._rt.leaf_nodes[0]), 'DURATION'),
    ('p', lambda u: u.subdivide(u._rt.leaf_nodes[0], (1, 1)), 'SUBDIVISION'),
    ('p', lambda u: u.make_rest(u._rt.leaf_nodes[0]), 'SUBDIVISION'),
    ('p', lambda u: u._rt.set_node_data(u._rt.leaf_nodes[1], tied=True), 'SUBDIVISION'),
    ('p', lambda u: None, 'PULSE'),
])
@pytest.mark.parametrize('cls', ['TemporalUnit', 'CompositionalUnit'])
def test_the_type_is_that_of_the_rhythm_as_it_stands(cls, start, edit, name):
    from klotho import chronos, thetos
    unit = getattr(chronos if cls == 'TemporalUnit' else thetos, cls)(tempus='4/4', prolatio=start)
    edit(unit)
    assert unit.type.name == name
    assert f'Prolatio: {name.capitalize()}' in str(unit)
