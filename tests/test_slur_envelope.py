"""An envelope with ``control=True`` keeps moving through a slur.

A slur is one synth, and each of its later notes writes to that synth. The
numbers those notes carried for the enveloped setting took the setting off
the curve, so from the second note on it stood still until the next note.
The levels here are read off the sound and compared with the straight line
that was drawn; the curve moves every 30 ms, which is the tolerance.
"""
from pathlib import Path

import numpy as np
import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Score, SynthDefFX as FX, SynthDefInstrument as Inst,
)
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_events, convert_to_sc_events,
)
from klotho.utils.playback.supersonic.registry import (
    clear_runtime, register_compiled_file,
)
from tests.desk_render import HAS_NODE, HAS_SCSYNTH, RATE, render

heard = pytest.mark.skipif(not (HAS_NODE and HAS_SCSYNTH),
                           reason="needs scsynth and node")
DEFS = Path(__file__).parent / 'fixtures' / 'synthdefs'


@pytest.fixture(autouse=True)
def tones():
    register_compiled_file(DEFS / 'desk_tone.scsyndef', kind='inst')
    register_compiled_file(DEFS / 'desk_scale.scsyndef', kind='fx')
    yield
    clear_runtime()


def four(inst='desk_tone', slur=True):
    """Four notes of half a second and their leaves."""
    u = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=120, inst=inst)
    leaves = list(u._rt.leaf_nodes)
    if slur:
        u.apply_slur(node=leaves)
    return u, leaves


def on_track(*units, **track):
    s = Score()
    s.track('t', **track)
    for u in units:
        s.add(u, track='t')
    return s


def level(audio, at):
    i, n = int((at - .01) * RATE), int(.02 * RATE)
    wave = np.exp(-2j * np.pi * 1000 * np.arange(i, i + n) / RATE)
    return 2 * abs((audio[0, i:i + n] * wave).mean())


def follows(audio, line, times, slope):
    for t in times:
        assert level(audio, t) == pytest.approx(line(t), abs=slope * .045), t


INSIDE = (.1, .4, .6, .9, 1.1, 1.4, 1.6, 1.9)


@heard
def test_the_curve_runs_through_all_notes_of_the_slur():
    u, leaves = four()
    u.apply_envelope(Env([0, .1]), 'ampL', leaves, control=True)
    follows(render(on_track(u)), lambda t: .05 * t, INSIDE, .05)


@heard
def test_a_note_written_by_hand_stands_out_and_the_curve_returns():
    u, leaves = four()
    u.apply_envelope(Env([0, .1]), 'ampL', leaves, control=True)
    u.set_pfields(leaves[2], ampL=.02)
    a = render(on_track(u))
    follows(a, lambda t: .05 * t, (.1, .6, .9, 1.6, 1.9), .05)
    follows(a, lambda t: .02, (1.1, 1.25, 1.4), .002)


@heard
def test_a_curve_that_begins_and_ends_inside_the_slur():
    u, leaves = four()
    u.set_pfields(leaves[0], ampL=.09)
    u.set_pfields(leaves[3], ampL=.03)
    u.apply_envelope(Env([0, .1]), 'ampL', leaves[1:3], control=True)
    a = render(on_track(u))
    follows(a, lambda t: .09, (.1, .25, .4), .002)
    follows(a, lambda t: .1 * (t - .5), (.6, .9, 1.1, 1.4), .1)
    follows(a, lambda t: .03, (1.6, 1.9), .002)


@heard
def test_two_curves_one_after_the_other_in_one_slur():
    u, leaves = four()
    u.apply_envelope(Env([0, .1]), 'ampL', leaves[:2], control=True)
    u.apply_envelope(Env([.1, 0]), 'ampL', leaves[2:], control=True)
    a = render(on_track(u))
    follows(a, lambda t: .1 * t, (.1, .4, .6, .9), .1)
    follows(a, lambda t: .1 * (2 - t), (1.1, 1.4, 1.6, 1.9), .1)


@heard
def test_a_loop_plays_the_curve_again_also_after_a_note_by_hand():
    u, leaves = four()
    u.apply_envelope(Env([0, .1]), 'ampL', leaves, control=True)
    u.set_pfields(leaves[2], ampL=.02)
    a = render(on_track(u), loop=3, seconds=6.5)
    for cycle in (0, 2, 4):
        follows(a, lambda t: .05 * (t - cycle),
                [cycle + t for t in (.2, .6, .9, 1.6, 1.9)], .05)
        follows(a, lambda t: .02, [cycle + 1.1, cycle + 1.4], .002)


@heard
def test_an_effect_that_a_unit_plays_follows_the_curve_too():
    fx = FX('desk_scale')
    moves, leaves = four(fx, slur=False)
    moves.apply_envelope(Env([0, 1]), 'by', leaves, control=True)
    tone = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=120,
              inst='desk_tone')
    a = render(on_track(tone, moves, inserts=[fx]))
    follows(a, lambda t: .05 * t, INSIDE, .05)


@pytest.mark.parametrize('lower', [
    lambda u: convert_to_sc_events(u),
    lambda u: convert_score_to_sc_events(on_track(u))['events'],
], ids=['unit', 'score'])
def test_other_settings_and_uncovered_notes_are_still_written(lower):
    u, leaves = four()
    u.set_pfields(leaves, ampR=.07, ampL=.01)
    u.apply_envelope(Env([0, .1]), 'ampL', leaves[:3], control=True)
    events = lower(u)
    events = events['events'] if isinstance(events, dict) else events
    sets = [e for e in events if e['type'] == 'set']
    assert ['ampL' in e['pfields'] for e in sets] == [False, False, True]
    assert all(e['pfields']['ampR'] == .07 for e in sets)
    assert not any('_ownNode' in e for e in events)


def test_a_baked_envelope_still_writes_its_number_on_every_note():
    u, leaves = four()
    u.apply_envelope(Env([0, .1]), 'ampL', leaves)
    events = convert_score_to_sc_events(on_track(u))['events']
    assert [e['pfields']['ampL'] for e in events] == pytest.approx(
        [0, .025, .05, .075])


@pytest.mark.parametrize('env', [
    Env([.1, .1, .02, .02], times=[1, 0, 1]),            # jumps on a note
    Env([.01, .1], curve=3), Env([.01, .1], warp='exp'),
], ids=['jump', 'bent', 'exponential'])
def test_the_curves_own_numbers_are_known_on_any_shape(env):
    u, leaves = four()
    u.apply_envelope(env, 'ampL', leaves, control=True)
    events = convert_score_to_sc_events(on_track(u))['events']
    assert not any('ampL' in e['pfields'] for e in events[1:])


@pytest.mark.parametrize('by_hand', [[1], [1, 2]], ids=['first', 'all'])
def test_a_curve_does_not_take_over_notes_written_by_hand(by_hand):
    u, leaves = four()
    u.apply_envelope(Env([0, .1]), 'ampL', leaves[1:3], control=True)
    u.set_pfields([leaves[i] for i in by_hand], ampL=.09)
    p = convert_score_to_sc_events(on_track(u))
    starts = [t['startTime'] for d in p['control_data']['descriptors']
              for t in d['targets']]
    assert starts == ([1.0] if by_hand == [1] else [])
    written = [e['start'] for e in p['events'] if 'ampL' in e['pfields']]
    assert [.5 * i for i in by_hand] == [t for t in written if .5 <= t < 1.5]
