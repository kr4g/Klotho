"""``Score.write`` names what the SuperCollider player leaves out.

The expected sentences come from playing such files in Klotho-SC's
``EventScheduler`` on a real server (October 2026 branch) and measuring a
tone on each track: gain, pan, mute, send, group, side input and curves on a
strip or an effect had no effect; a track with ``Parallel`` was silent; a
curve over notes was followed exactly; and two curves with tables of 668 and
512 points were both read as 590 long.
"""
import json
import warnings

import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Parallel, Score, SynthDefFX as FX, dry, over,
)


def score(**track):
    s = Score()
    s.track('pad', **track)
    s.track('kick')
    for t in ('pad', 'kick'):
        s.add(UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
                 inst='kl_tri'), name=t, track=t)
    return s


def written(s, tmp_path):
    """``(warning text, file)`` of writing *s*."""
    path = tmp_path / 'piece.json'
    with warnings.catch_warnings(record=True) as got:
        warnings.simplefilter('always')
        s.write(str(path))
    assert len(got) <= 1
    if got:
        # It points at the composer's line, not into the library.
        assert got[0].filename == __file__
    return (str(got[0].message) if got else ''), json.loads(path.read_text())


@pytest.mark.parametrize('track', [
    {}, {'inserts': [FX('kl_reverb')]}, {'gain': 1, 'pan': 0},
    {'notes': {'pan': over(Env([-1, 1]), 'pad')}},
], ids=['bare', 'insert', 'neutral', 'curve over notes'])
def test_a_file_the_player_plays_in_full_is_written_quietly(track, tmp_path):
    assert written(score(**track), tmp_path)[0] == ''


@pytest.mark.parametrize('track', [
    {'gain': 0.5}, {'pan': -1}, {'mute': True}, {'out': 'kick'},
    {'sends': {'kick': 0.5}},
], ids=lambda t: next(iter(t)))
def test_track_settings_are_named_and_still_in_the_file(track, tmp_path):
    said, file = written(score(**track), tmp_path)
    assert "set on 'pad' are left out" in said
    assert "'kick'" not in said
    assert 'pad' in file['meta']['mixer']['strips']


def test_parallel_is_announced_as_silence(tmp_path):
    s = score(inserts=[Parallel([dry, FX('kl_bitcrush')])])
    assert "are silent: 'pad'" in written(s, tmp_path)[0]


def test_a_side_input_is_named_also_inside_a_branch(tmp_path):
    duck = FX('kl_duck', key='kick')
    said, _ = written(score(inserts=[duck]), tmp_path)
    assert "do not hear it, on 'pad'" in said
    said, _ = written(score(inserts=[Parallel([dry, FX('kl_duck', key='kick')])]),
                      tmp_path)
    assert "do not hear it, on 'pad'" in said


def test_a_curve_on_an_effect_is_named(tmp_path):
    s = score(inserts=[FX('kl_lpf', freq=over(Env([300, 6000]), 'pad'))])
    said, _ = written(s, tmp_path)
    assert 'stand still' in said and 'left out' not in said


def test_curves_with_tables_of_two_lengths(tmp_path):
    s = Score()
    for t, bpm in (('slow', 12), ('fast', 120)):    # 20 s and 2 s
        s.track(t)
        s.add(UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=bpm,
                 inst='kl_tri'), name=t, track=t)
        s.track(t, notes={'pan': over(Env([-1, 1]), t)})
    assert 'wrong place' in written(s, tmp_path)[0]
