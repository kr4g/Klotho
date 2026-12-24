"""Defects a review of the first version of the desk found, one test each.

Audio through a real scsynth where the defect was audible, messages or the
payload where it was not.  ``A`` is the level of the test tone.
"""
from pathlib import Path

import numpy as np
import pytest

from klotho import render as klotho_render
from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Parallel, Score, SynthDefFX as FX,
    SynthDefInstrument as Inst, dry, over, pre,
)
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_events,
)
from tests.desk_render import HAS_NODE, HAS_SCSYNTH, render, stream
from tests.test_mixer_render import A, close_db, levels, note, tones  # noqa: F401

heard = pytest.mark.skipif(not (HAS_NODE and HAS_SCSYNTH),
                           reason="needs scsynth and node")
node = pytest.mark.skipif(not HAS_NODE, reason="needs node")


def fx_unit(fx, bpm=60, **settings):
    u = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=bpm)
    u.set_instrument(0, fx)
    u.leaves.set(**settings)
    return u


@heard
def test_curve_takes_hold_of_a_slur_already_under_way(capsys):
    u = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60,
           inst=Inst.from_manifest('desk_tone'))
    u.leaves.set(level=0.5)
    u.apply_slur(0)
    s = Score()
    s.track('a', notes={'level': over(Env([0.2, 1]), 2.2, 3.8)})
    s.add(u, track='a')
    out = render(s)
    close_db(levels(out, 1.5)[0], A * 0.5)
    close_db(levels(out, 3.0, width=0.02)[0], A * 0.6, tol=0.3)
    assert 'no note' not in capsys.readouterr().out


@heard
@pytest.mark.parametrize('by', [
    over(Env([1, 0.5]), 4, 6), [1.0, over(Env([1, 0.5]), 4, 6)],
    (1.0, over(Env([1, 0.5]), 4, 6))])
def test_unit_and_desk_may_share_an_effect(by):
    """The unit plays the effect from 0 on, the desk moves it later."""
    fx = FX('desk_scale', by=by)
    s = Score()
    s.track('a', inserts=[fx])
    note(s, 'a', dur=6.5)
    s.add(fx_unit(fx, by=0.2))
    out = render(s)
    close_db(levels(out, 2)[0], A * 0.2)
    close_db(levels(out, 5, width=0.02)[0], A * 0.75, tol=0.1)


@heard
def test_unit_playing_another_setting_of_a_moved_effect():
    fx = FX('kl_lpf', freq=over(Env([300, 6000]), 1, 2))
    s = Score()
    s.track('a', inserts=[fx])
    note(s, 'a', dur=4)
    s.add(fx_unit(fx, rq=0.8))
    render(s)


@heard
def test_solo_hushes_notes_on_channels_the_sound_passes_through():
    s = Score()
    s.track('kick', out='drums')
    s.track('drums')
    note(s, 'kick')
    note(s, 'drums', freq=700)
    note(s, None, freq=500, dur=2)
    out = render(s, solo='kick')
    close_db(levels(out)[0], A)
    for f in (700, 500):
        close_db(levels(out, freq=f)[0], 0)
    p = convert_score_to_sc_events(s, solo='kick')
    assert max(e['start'] + e['dur'] for e in p['events']) == 2


@heard
@pytest.mark.parametrize('how', ['group', 'send'])
def test_solo_leaves_ducking_by_a_supplied_key(how):
    s = Score()
    s.track('kick', **({'out': 'key'} if how == 'group'
                       else {'sends': {'key': pre(1)}}))
    s.track('key', gain=1 if how == 'group' else 0)
    s.track('pad', inserts=[FX('kl_duck', key='key', depth=0.6)])
    note(s, 'pad')
    note(s, 'kick', freq=300)
    out = render(s, solo='pad')
    close_db(levels(out)[0], A * 0.4, tol=0.1)
    close_db(levels(out, freq=300)[0], 0)


@heard
def test_stems_under_solo_and_with_a_send_to_main():
    s = Score()
    s.track('a', gain=0.8, sends={'main': 0.5})
    s.track('b')
    s.track('c', out='g', sends={'main': over(Env([0, 1]), 0, 1)})
    s.track('g')
    for i, n in enumerate('abc'):
        note(s, n, freq=1000 + 200 * i)
    for solo in (None, 'a'):
        audio, layout = render(s, stems=True, solo=solo)
        assert [x['name'] for x in layout] == (['a'] if solo else list('abcg'))
        total = sum(audio[2 + 2 * i:4 + 2 * i] for i in range(len(layout)))
        assert np.abs(audio[:2] - total).max() < 1e-6
        close_db(levels(audio)[0], A * 0.8 * 1.5)
        # and render() cuts the same files
        parts = klotho_render(s, stems=True, solo=solo, ring_time=1)
        n = min(audio.shape[1], parts['a'].shape[1])
        assert np.abs(parts['a'][:, :n] - audio[2:4, :n]).max() < 1e-6


def test_a_level_inside_a_chain_is_refused():
    with pytest.raises(TypeError, match='belongs to a whole branch'):
        Parallel([dry, [FX('kl_distortion'), (0.4, FX('kl_bitcrush'))]])


@heard
def test_resting_value_comes_from_the_earliest_curve():
    s = Score()
    for i, n in enumerate(('one', 'two', 'three')):
        note(s, 'a' if 'a' in s.tracks else None, start=i, name=n)
        s[n].track = 'a'
    s.track('a', gain=[over(Env([1, 0.5]), 'three'), over(Env([0.1, 1]), 'two')])
    close_db(levels(render(s))[0], A * 0.1)


def test_start_time_moves_the_music():
    s = Score()
    s.new(4, 1, 'kl_tri', name='one')
    s.new(5, 1, 'kl_tri', name='two')
    s.track('main', gain=over(Env([0, 1]), 'two'))
    p = convert_score_to_sc_events(s, start_time=0)
    assert min(e['start'] for e in p['events'] if e['type'] == 'new') == 0
    assert min(e['start'] for e in p['events']) == 0
    assert p['control_data']['descriptors'][0]['start'] == 1


@heard
def test_mute_takes_booleans_anywhere():
    s = Score()
    s.track('a', mute=lambda t: t > 1)
    note(s, 'a', dur=2)
    out = render(s)
    close_db(levels(out, 0.5)[0], A)
    close_db(levels(out, 1.5)[0], 0)
    s.track('a', mute=[True, over(Env([1, 0]), 0.9, 1)])
    out = render(s)
    close_db(levels(out, 0.5)[0], 0)
    close_db(levels(out, 1.5)[0], A)


@node
def test_a_curve_after_the_last_note_does_not_lengthen_a_loop():
    s = Score()
    s.track('main', gain=over(Env([1, 0]), 6, 10))
    s.new(0, 2, 'kl_tri')
    r, _ = stream(s, loop=3)
    on = [m[0] for m in r['messages'] if m[1] == '/s_new' and m[2] == 'kl_tri']
    assert on == [0, 2, 4]
    assert not [m for m in r['messages'] if m[1] == '/n_map']
    # Played once, it fades the tail.
    r, _ = stream(s)
    assert [m[0] for m in r['messages'] if m[1] == '/n_map'] == [6]


def test_neutral_settings_do_not_stand_in_the_way_of_speakers():
    s = Score()
    s.track('a', gain=1, pan=0, sends={})
    s.track('a', speakers=[1, 2, 3, 4])
    with pytest.raises(ValueError, match='stereo tracks only'):
        s.track('a', gain=0.5)
