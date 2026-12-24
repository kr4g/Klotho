"""The desk, heard: level, pan, sends, parallel effects and curves by number.

Every score here goes through Klotho's own lowering and scheduler and then a
real scsynth, offline (see desk_render.py).  Expected values are the formulas
of the mixer guide worked out by hand, in decibels; none is taken from a
previous run.  Skipped where scsynth or Node is not installed; the message
tests in test_mixer_stream.py cover the routing there.
"""
import math
from pathlib import Path

import numpy as np
import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Parallel, Score, SynthDefFX as FX,
    SynthDefInstrument as Inst, dry, over, pre,
)
from klotho.utils.playback.supersonic.registry import (
    clear_runtime, register_compiled_file,
)
from tests.desk_render import HAS_NODE, HAS_SCSYNTH, RATE, render

pytestmark = pytest.mark.skipif(
    not (HAS_NODE and HAS_SCSYNTH), reason="needs scsynth and node")

DEFS = Path(__file__).parent / 'fixtures' / 'synthdefs'
A = 0.1                         # the tone's own level on both sides


@pytest.fixture(autouse=True)
def tones():
    for n in ('desk_tone', 'desk_tone2', 'desk_tone_plain', 'desk_click'):
        register_compiled_file(DEFS / f'{n}.scsyndef', kind='inst')
    register_compiled_file(DEFS / 'desk_scale.scsyndef', kind='fx')
    yield
    clear_runtime()


def note(score, track, start=0.0, dur=1.0, inst='desk_tone', **kw):
    return score.new(start, dur, inst, track=track, **kw)


def levels(audio, at=0.5, freq=1000.0, width=0.1):
    """Amplitude of a sine at *freq* on each channel around *at* seconds."""
    i, n = int((at - width / 2) * RATE), int(width * RATE)
    t = np.arange(i, i + n) / RATE
    ref = np.exp(-2j * np.pi * freq * t)
    return 2 * np.abs((audio[:, i:i + n] * ref).mean(axis=1))


def db(x):
    return 20 * math.log10(x)


def close_db(got, want, tol=0.02):
    """Same level within *tol* dB; silence means below -100 dB."""
    if want == 0:
        assert got < 1e-5, got
    else:
        assert got > 0 and abs(db(got / want)) < tol, (got, want)


# --- a desk nobody touched ------------------------------------------------

def test_neutral_strip_is_bit_for_bit_nothing():
    """A pan of 0, width of 1 and gain of 1 on a channel that has a strip
    (forced by a send at 0) give the very samples of a channel without."""
    def build(strip):
        s = Score()
        s.track('a', **({'sends': {'nowhere': 0}} if strip else {}))
        s.track('nowhere')
        note(s, 'a', ampL=0.1, ampR=0.03)
        return render(s)
    assert np.array_equal(build(True), build(False))


# --- level, pan, width ------------------------------------------------------

@pytest.mark.parametrize('gain', [0, 0.5, 1, 2])
def test_gain(gain):
    s = Score()
    s.track('a', gain=gain)
    note(s, 'a')
    for got in levels(render(s)):
        close_db(got, A * gain)


HALF = math.sqrt(0.5)
C22, S22 = math.cos(math.pi / 8), math.sin(math.pi / 8)
BALANCE = {-1: (1, 0), -0.5: (1, HALF), 0: (1, 1), 0.5: (HALF, 1), 1: (0, 1)}
POWER = {-1: (math.sqrt(2), 0), -0.5: (math.sqrt(2) * C22, math.sqrt(2) * S22),
         0: (1, 1), 0.5: (math.sqrt(2) * S22, math.sqrt(2) * C22),
         1: (0, math.sqrt(2))}


@pytest.mark.parametrize('law,table', [('balance', BALANCE), ('power', POWER)])
@pytest.mark.parametrize('pan', [-1, -0.5, 0, 0.5, 1])
def test_pan_laws(law, table, pan):
    s = Score()
    s.track('a', pan=pan, pan_law=law)
    note(s, 'a')
    for got, want in zip(levels(render(s)), table[pan]):
        close_db(got, A * want)


@pytest.mark.parametrize('width,left,right', [
    # left 0.1, right 0.06: middle 0.08, side 0.02
    (0, 0.08, 0.08), (0.5, 0.09, 0.07), (1, 0.10, 0.06), (2, 0.12, 0.04)])
def test_width_keeps_the_middle(width, left, right):
    s = Score()
    s.track('a', width=width)
    note(s, 'a', ampL=0.1, ampR=0.06)
    got = levels(render(s))
    close_db(got[0], left)
    close_db(got[1], right)


def test_mute_silences_the_channel_and_all_its_sends():
    s = Score()
    s.track('a', mute=True, sends={'r1': 1, 'r2': pre(1)})
    s.track('r1')
    s.track('r2')
    note(s, 'a')
    assert np.abs(render(s)).max() == 0


# --- sends ------------------------------------------------------------------

@pytest.mark.parametrize('send,want', [
    # the return is hard left, the sender hard right: they stay apart
    (0.25, 0.5 * 0.25), (pre(0.25), 0.25)])
def test_send_after_and_before_the_fader(send, want):
    s = Score()
    s.track('a', gain=0.5, sends={'back': send})
    s.track('back', inserts=[FX('desk_scale', by=0.5)])
    note(s, 'a')
    # direct 0.5 plus the return, same phase
    for got in levels(render(s)):
        close_db(got, A * (0.5 + 0.5 * want))


def test_send_after_the_fader_follows_the_pan_and_before_does_not():
    for send, right in ((1, 0), (pre(1), A)):
        s = Score()
        s.track('a', pan=-1, sends={'back': send})
        s.track('back')
        note(s, 'a')
        close_db(levels(render(s))[1], right)


def test_fader_down_leaves_only_the_pre_send():
    s = Score()
    s.track('a', gain=0, sends={'back': pre(1)})
    s.track('back', inserts=[FX('desk_scale', by=0.25)])
    note(s, 'a')
    close_db(levels(render(s))[0], A * 0.25)


def test_a_return_may_send_on_and_order_of_declaring_is_free():
    def build(names):
        what = {
            'one': dict(sends={'two': 0.5}, inserts=[FX('desk_scale', by=0.5)]),
            'a': dict(gain=0, sends={'one': pre(1)}),
            'two': dict(inserts=[FX('desk_scale', by=0.1)]),
        }
        s = Score()
        for n in names:
            s.track(n, **what[n])
        note(s, 'a')
        return render(s)
    first = build(['a', 'one', 'two'])
    # one: 0.5; two: 0.5 * 0.5 * 0.1
    close_db(levels(first)[0], A * (0.5 + 0.025))
    for names in (['two', 'one', 'a'], ['one', 'a', 'two']):
        assert np.array_equal(first, build(names))


def test_group_carries_its_members():
    s = Score()
    s.track('k', out='drums')
    s.track('h', out='drums', gain=0.5)
    s.track('drums', gain=0.5, inserts=[FX('desk_scale', by=0.5)])
    note(s, 'k')
    note(s, 'h')
    close_db(levels(render(s))[0], A * 1.5 * 0.5 * 0.5)


def test_two_equal_channels_add_six_decibels_and_stems_add_to_the_mix():
    s = Score()
    s.track('a', pan=-0.5, sends={'back': 0.3})
    s.track('b', out='grp')
    s.track('grp', gain=0.7)
    s.track('back', inserts=[FX('kl_reverb', mix=1)])
    note(s, 'a')
    note(s, 'b', freq=700)
    audio, layout = render(s, stems=True)
    assert [x['name'] for x in layout] == ['a', 'grp', 'back']
    total = sum(audio[2 + 2 * i:4 + 2 * i] for i in range(3))
    assert np.abs(audio[:2]).max() > 0.05
    assert np.abs(audio[:2] - total).max() < 1e-6

    two = Score()
    for n in 'ab':
        two.track(n)
        note(two, n)
    close_db(levels(render(two))[0], 2 * A)


def test_main_has_a_fader_too():
    s = Score()
    s.track('main', gain=0.5, pan=1)
    note(s, None)
    got = levels(render(s))
    close_db(got[0], 0)
    close_db(got[1], A * 0.5)


# --- parallel ---------------------------------------------------------------

def test_parallel_levels_add_up():
    s = Score()
    s.track('a', inserts=[Parallel([
        dry, (0.4, [FX('desk_scale', by=0.5), FX('desk_scale', by=0.5)])])])
    note(s, 'a')
    close_db(levels(render(s))[0], A * (1 + 0.4 * 0.25))


def test_parallel_between_other_effects_and_inside_another():
    inner = Parallel([dry, (0.5, FX('desk_scale', by=0.5))])       # 1.25
    s = Score()
    s.track('a', inserts=[
        FX('desk_scale', by=0.5),
        Parallel([(0.2, dry), inner]),                             # 1.45
        FX('desk_scale', by=0.8)])
    note(s, 'a')
    close_db(levels(render(s))[0], A * 0.5 * 1.45 * 0.8)


@pytest.mark.parametrize('mix', [0, 0.25, 0.5, 1])
def test_parallel_mix_is_equal_power(mix):
    s = Score()
    s.track('a', inserts=[Parallel(FX('desk_scale', by=0.1), mix=mix)])
    note(s, 'a')
    a = mix * math.pi / 2
    close_db(levels(render(s))[0], A * (math.cos(a) + 0.1 * math.sin(a)))


# --- listening to another channel -------------------------------------------

@pytest.mark.parametrize('kick_gain', [1, 0])
def test_ducking_follows_the_key_whatever_its_fader(kick_gain):
    s = Score()
    s.track('kick', gain=kick_gain)
    s.track('pad', inserts=[FX('kl_duck', key='kick', depth=0.6,
                               releaseTime=0.05)])
    note(s, 'pad', dur=2.0)
    note(s, 'kick', start=0.5, dur=0.5, freq=300)
    out = render(s)
    close_db(levels(out, 0.3)[0], A)
    close_db(levels(out, 0.8)[0], A * 0.4, tol=0.1)
    close_db(levels(out, 1.8)[0], A, tol=0.1)
    assert (levels(out, 0.8, freq=300)[0] > 0.05) == bool(kick_gain)


def test_compressor_turns_down_what_is_over_the_threshold():
    """A steady 0.4 with the threshold at 0.1 and ratio 4: 12.04 dB over,
    3.01 dB of it remains, so the tone leaves at 0.1 * 4**(1/4)."""
    s = Score()
    s.track('a', inserts=[FX('kl_comp', thresh=0.1, ratio=4, releaseTime=1)])
    note(s, 'a', dur=2.0, ampL=0.4, ampR=0.4)
    close_db(levels(render(s), 1.5)[0], 0.1 * 4 ** 0.25, tol=0.3)


def test_compressor_below_the_threshold_changes_nothing():
    s = Score()
    s.track('a', inserts=[FX('kl_comp', thresh=0.5)])
    note(s, 'a')
    close_db(levels(render(s))[0], A)


# --- curves -----------------------------------------------------------------

def three_units(inst='desk_tone', track='a', insts=None):
    """Three one-bar units of 2 s each, a tone held through each bar."""
    s = Score()
    for i, name in enumerate(('one', 'two', 'three')):
        s.append(UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=120,
                    inst=Inst.from_manifest((insts or [inst] * 3)[i])),
                 name=name, track=None)
    if track:
        s.track(track)
        for it in s.items():
            it.track = track
    return s


def test_one_pan_curve_over_three_units():
    """-1, 1, 0 over six seconds: at 1.5 s it is at 0, at 3 s at +1, at 4.5 s
    at +0.5, at 6 s in the middle."""
    s = three_units()
    s.track('a', pan=over(Env([-1, 1, 0]), 'one', 'three'))
    out = render(s)
    for t, p in ((0.75, -0.5), (1.5, 0), (2.25, 0.5), (2.9, 14 / 15),
                 (4.5, 0.5)):
        left, right = levels(out, t, width=0.02)
        close_db(left, A * math.cos(max(p, 0) * math.pi / 2), tol=0.4)
        close_db(right, A * math.cos(max(-p, 0) * math.pi / 2), tol=0.4)


def test_a_curve_rests_before_and_holds_after():
    s = three_units()
    s.track('a', gain=over(Env([0.2, 0.8]), 'two'))
    out = render(s)
    for t, want in ((1, 0.2), (3, 0.5), (5, 0.8)):
        close_db(levels(out, t, width=0.02)[0], A * want, tol=0.2)
    s.track('a', gain=[1, over(Env([0.2, 0.8]), 'two')])
    close_db(levels(render(s), 1)[0], A)


def test_function_of_seconds():
    s = three_units()
    s.track('a', gain=over(lambda t: 0.1 + 0.4 * t, 'two'))
    close_db(levels(render(s), 3.5, width=0.02)[0], A * 0.7, tol=0.1)


def test_curves_on_a_send_an_effect_and_a_branch():
    ramp = over(Env([0, 1]), 'one', 'three')            # t / 6
    for track in (
            dict(gain=0, sends={'back': pre(ramp)}),
            dict(inserts=[FX('desk_scale', by=ramp)]),
            dict(inserts=[Parallel([(ramp, dry)])]),
            dict(mute=over(Env([1, 0]), 'one', 'three'))):
        s = three_units()
        s.track('back')
        s.track('a', **track)
        close_db(levels(render(s), 3, width=0.02)[0], A * 0.5, tol=0.1)


def test_one_curve_over_the_notes_of_three_units_and_two_instruments():
    s = three_units(insts=['desk_tone', 'desk_tone2', 'desk_tone'])
    s.track('a', notes={'level': over(Env([0, 1]), 'one', 'three')})
    out = render(s)
    for t in (1.0, 1.9, 2.5, 4.5, 5.5):
        close_db(levels(out, t, width=0.01)[0], A * t / 6, tol=0.25)


def test_a_five_minute_curve_does_not_step():
    """The largest jump between neighbouring 10 ms windows stays at what a
    straight line does (a table of 512 points would jump every 0.6 s)."""
    s = Score()
    s.new(0, 300, 'desk_tone', track=None, name='long')
    s.track('a', gain=over(Env([0, 1]), 'long'))
    s['long'].track = 'a'
    r = render(s, seconds=20)
    w = [levels(r, t, width=0.01)[0] for t in np.arange(10, 14, 0.01)]
    assert np.diff(w).max() < 3 * A * 0.01 / 300


def test_loop_puts_the_resting_value_back():
    s = three_units()
    s.track('a', gain=[1, over(Env([0.5, 0.25]), 'two')])
    out = render(s, seconds=13, loop=2)
    for t, want in ((1, 1), (3, 0.375), (5, 0.25), (7, 1), (9, 0.375)):
        close_db(levels(out, t, width=0.02)[0], A * want, tol=0.2)


# --- solo and tails ---------------------------------------------------------

def test_solo():
    s = Score()
    s.track('a', sends={'back': 0.5})
    s.track('b', sends={'back': 0.5})
    s.track('back', inserts=[FX('desk_scale', by=0.5)])
    note(s, 'a')
    note(s, 'b', freq=700)
    one = render(s, solo='a')
    close_db(levels(one)[0], A * 1.25)
    close_db(levels(one, freq=700)[0], 0)
    ret = render(s, solo='back')
    close_db(levels(ret)[0], A * 0.25)
    close_db(levels(ret, freq=700)[0], A * 0.25)


def test_a_returns_tail_outlives_the_last_note():
    s = Score()
    s.track('a', gain=0, sends={'hall': pre(1)})
    s.track('hall', inserts=[FX('kl_reverb', mix=1, room=0.9)])
    note(s, 'a', dur=0.5)
    out = render(s, ring=3)
    tail = np.abs(out[:, int(1.5 * RATE):int(1.6 * RATE)]).max()
    assert tail > 1e-4


def test_each_curve_reads_its_own_table():
    """A long table before a short one: the second must not start inside it."""
    s = Score()
    s.new(0, 30, 'desk_tone', name='long', track=None)
    s.track('a', gain=over(Env([1, 0.5]), 'long'),
            pan=over(Env([0, 1]), 0, 2))
    s['long'].track = 'a'
    left, right = levels(render(s, seconds=3), 1.0, width=0.02)
    g = 1 - 0.5 / 30
    close_db(right, A * g)
    close_db(left, A * g * math.cos(math.pi / 4), tol=0.1)


def test_solo_on_the_second_of_two_returns_keeps_its_supply():
    s = Score()
    s.track('a', sends={'one': 0.5})
    s.track('one', sends={'two': 0.5})
    s.track('two')
    note(s, 'a')
    close_db(levels(render(s, solo='two'))[0], A * 0.25)


def test_a_long_envelope_inside_one_unit_moves_every_30_ms():
    """apply_envelope has 512 points however long the unit is. Over 60 s they
    lie 117 ms apart; the level must still move about every 30 ms, so no
    20 ms window may jump by a whole point (1/512 of the range)."""
    s = Score()
    u = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=4,
           inst=Inst.from_manifest('desk_tone'))
    u.apply_envelope(Env([0, 1]), 'level', node=0, control=True)
    s.add(u)
    r = render(s, seconds=14)
    at = np.arange(10, 13, 0.02)
    w = np.array([levels(r, t, width=0.01)[0] for t in at])
    # It follows the line, and in steps of a quarter point, not whole ones.
    assert np.abs(w - A * (at - 0.015) / 60).max() < A * 0.03 / 60 * 1.1
    assert np.diff(w).max() < A / 512 * 0.5
