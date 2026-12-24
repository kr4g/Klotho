"""render(): the Python message stream against the real JavaScript scheduler,
and the files it writes."""
import math

import numpy as np
import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Parallel, Score, SynthDefFX as FX,
    SynthDefInstrument as Inst, SynthDefKit, dry, over, pre,
)
from klotho.thetos.spatial import SpeakerArray
from klotho.tonos import Chord
from klotho.utils.playback._helpers import convert_numpy_types
from klotho.utils.playback.supersonic import offline
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_events, convert_to_sc_payload,
)
from klotho.utils.playback.supersonic.engine import serialize_control_data
from klotho import render
from tests.desk_render import HAS_NODE, HAS_SCSYNTH, PROBE
from tests.test_mixer_guide import blocks, the_score

node = pytest.mark.skipif(not HAS_NODE, reason="needs node")
synth = pytest.mark.skipif(not HAS_SCSYNTH, reason="needs scsynth")


def uc(inst='kl_tri', **k):
    return UC(tempus='4/4', prolatio=(1, (2, (1, 1)), 1, -1), beat='1/4',
              bpm=120, inst=inst, **k)


def inserts():
    s = Score()
    fx = FX('kl_lpf', freq=500)
    s.track('a', inserts=[fx, FX('kl_reverb')])
    s.track('b')
    s.track('main', inserts=[FX('chip_echo')])
    s.add(uc(), track='b')
    s.add(uc('kl_kicktone'), track='a')
    k = uc()
    k.set_instrument(0, fx)
    k.leaves.set(freq=lambda c: 200 + 100 * c.index)
    s.add(k, at=2.0)
    return s


def envelopes_and_slurs():
    s = Score()
    s.track('a')
    u = uc()
    u.apply_envelope(Env([0, 1, 0]), ['amp', 'pan'], node=0, control=True)
    s.add(u, track='a')
    w = UC(tempus='4/4', prolatio=(1, 1, 1), beat='1/4', bpm=120, inst='kl_tri')
    w.leaves.set(freq=lambda c: [(300, 400), 500, (200, 250, 300)][c.index])
    w.apply_slur(0)
    s.append(w, track='a')
    return s


def loose():
    s = Score()
    s.track('z')
    h = s.new(0.5, None, 'kl_tri', freq=(300, 400), track='z')
    s.set(h, at=1, freq=500)
    s.release(h, at=2)
    s.prepend(uc())
    return s


def speakers():
    s = Score()
    s.track('ring', speakers=SpeakerArray.grid(
        cols=2, rows=2, col_spacing=2.0, row_spacing=2.0))
    u = uc()
    u.set(u.leaves, speaker=2)
    s.add(u, track='ring')
    s.track('st')
    s.add(uc(), track='st')
    return s


def samples():
    s = Score()
    s.track('k')
    s.add(uc(SynthDefKit.beatbox()), track='k')
    return s


def everything():
    s = the_score()
    s.track('room', inserts=[FX('kl_reverb', mix=1), FX('kl_duck', key='kick')])
    s.track('echo', sends={'room': 0.5}, inserts=[FX('chip_echo', mix=1)])
    s.track('drums', gain=over(Env([1, 0.5]), 'bridge'), inserts=[
        Parallel([dry, Parallel(FX('kl_comp'), mix=Env([0, 1]))])])
    s.track('kick', out='drums')
    s.track('lead', sends={'echo': pre(1), 'room': over(Env([0, 1]), 'verse')},
            pan=lambda t: math.sin(t), notes={'toneLPFRatio': Env([1, 4])},
            mute=[0, over(1, 'chorus')])
    s.track('main', gain=0.8, inserts=[FX('kl_comp')])
    return s


SCORES = [inserts, envelopes_and_slurs, loose, speakers, samples, everything]


def javascript(events, meta, control, sample_map, stems):
    import json
    import subprocess
    from klotho.thetos.instruments._shared import load_ss_manifest
    out = subprocess.run(
        ['node', str(PROBE)], text=True, capture_output=True, check=True,
        input=json.dumps(convert_numpy_types({
            'events': events, 'meta': meta,
            'controlData': serialize_control_data(control),
            'manifest': load_ss_manifest(), 'ringTime': 5,
            'sampleMap': sample_map, 'stemTaps': stems})))
    r = json.loads(out.stdout)
    assert r['error'] is None
    return [m for m in r['messages'] if m[1] not in ('/g_freeAll', '/n_free')]


def same(a, b):
    if isinstance(a, str) or isinstance(b, str):
        return a == b
    return abs(a - b) <= 1e-6 * max(1.0, abs(a))


def compare(events, meta, control, stems=False):
    names = sorted({v for e in events for v in (e.get('pfields') or {}).values()
                    if isinstance(v, str)})
    sample_map = {n: i for i, n in enumerate(names)}
    js = javascript(events, meta, control, sample_map, stems)
    py, _ = offline.message_stream(
        convert_numpy_types(events), convert_numpy_types(meta), control,
        samples=sample_map, stems=stems)
    js.sort(key=lambda m: round(m[0], 5))
    py = sorted(py, key=lambda m: round(m[0], 5))
    for a, b in zip(js, py):
        assert len(a) == len(b) and all(map(same, a, b)), (a[:14], b[:14])
    assert len(js) == len(py)
    return len(js)


@node
@pytest.mark.parametrize('stems', [False, True])
@pytest.mark.parametrize('build', SCORES, ids=lambda f: f.__name__)
def test_python_says_what_the_browser_says(build, stems):
    if build is speakers and stems:
        pytest.skip("on purpose: a file can hold every speaker, a browser "
                    "stem only the first two")
    p = convert_score_to_sc_events(build())
    assert compare(p['events'], p['meta'], p['control_data'], stems) > 10


@node
@pytest.mark.parametrize('i', range(8))
def test_guide_tasks_too(i):
    s = the_score()
    exec(blocks()[i][1], dict(score=s, Env=Env, FX=FX, Parallel=Parallel,
                              dry=dry, pre=pre, over=over))
    p = convert_score_to_sc_events(s)
    compare(p['events'], p['meta'], p['control_data'])


@node
def test_a_unit_without_a_score():
    u = uc()
    u.apply_envelope(Env([0, 1]), 'amp', node=0, control=True)
    p = convert_to_sc_payload(u)
    compare(p['events'], None, p['control_data'])


@synth
def test_files(tmp_path):
    out = render(everything(), tmp_path / 'piece', stems=True, ring_time=1)
    assert out['main'] == tmp_path / 'piece.wav'
    assert set(out) == {'main', 'snare', 'hat', 'bass', 'pad', 'lead', 'room',
                        'echo', 'drums'}
    import scipy.io.wavfile as wavfile
    rate, main = wavfile.read(out['main'])
    assert (rate, main.dtype, main.shape[1]) == (48000, np.float32, 2)
    assert abs(len(main) / rate - 7) < 0.01
    assert out['lead'] == tmp_path / 'piece_stems' / 'lead.wav'


@synth
def test_stems_add_up_to_the_mix():
    s = everything()
    s.track('main', gain=1, inserts=[])
    out = render(s, stems=True, ring_time=1)
    mix = out.pop('main')
    assert np.abs(mix).max() > 0.1
    assert np.abs(mix - sum(out.values())).max() < 1e-5


@synth
def test_more_tracks_than_the_browser_has_stems_for():
    s = Score()
    for i in range(40):
        s.track(f't{i}')
        s.new(0, 0.2, 'kl_tri', track=f't{i}', freq=200 + 10 * i, amp=0.02)
    out = render(s, stems=True, ring_time=0)
    assert len(out) == 41
    assert all(np.abs(x).max() > 0.001 for x in out.values())


@synth
def test_a_speaker_track_has_a_channel_for_each_speaker():
    out = render(speakers(), stems=True, ring_time=0)
    assert out['ring'].shape[0] == 4
    level = np.abs(out['ring']).max(axis=1)
    assert level[1] > 0.01 and level[2] > 0.01 and level[0] == level[3] == 0


@synth
def test_samples_and_bare_objects():
    assert np.abs(render(samples(), ring_time=0)).max() > 0.01
    assert np.abs(render(Chord(['1/1', '5/4', '3/2']), duration=0.3,
                         ring_time=0)).max() > 0.01


@synth
def test_solo():
    s = everything()
    full, one = render(s, ring_time=0), render(s, ring_time=0, solo='pad')
    assert 0 < np.abs(one).max() < np.abs(full).max()


def test_no_scsynth_says_how_to_get_one(monkeypatch):
    monkeypatch.setattr(offline, '_USUAL_PLACES', ())
    monkeypatch.delenv('SCSYNTH', raising=False)
    monkeypatch.setenv('PATH', '')
    with pytest.raises(RuntimeError, match='Install SuperCollider'):
        render(uc())


@synth
def test_refusals():
    with pytest.raises(ValueError, match='nothing to render'):
        render(Score())
    with pytest.raises(ValueError, match='needs a Score with tracks'):
        render(uc(), stems=True)


@synth
def test_notes_on_no_track_get_a_stem_of_their_own():
    for desk in (False, True):
        s = Score()
        s.track('a', **({'gain': 0.5} if desk else {}))
        s.track('main', inserts=[])
        s.new(0, 1, 'kl_tri', track='a', amp=0.2)
        s.new(0, 1, 'kl_tri', freq=300, amp=0.3)
        out = render(s, stems=True, ring_time=0)
        mix = out.pop('main')
        assert set(out) == {'a', 'untracked'}
        assert np.abs(mix - sum(out.values())).max() < 1e-6
        assert np.array_equal(mix, render(s, ring_time=0))


@synth
def test_recording_and_stored_curves_do_not_overwrite_each_other(tmp_path):
    s = everything()
    render(s, tmp_path / 'a.wav', ring_time=0)
    before = (tmp_path / 'a.wav').read_bytes()
    with pytest.raises(FileExistsError, match='Choose another name'):
        s.write(tmp_path / 'a.json')
    assert (tmp_path / 'a.wav').read_bytes() == before
    assert not (tmp_path / 'a.json').exists()
    s.write(tmp_path / 'b.json')
    s.write(tmp_path / 'b.json')                # its own file it may replace
    with pytest.raises(FileExistsError, match='holds the curves'):
        render(s, tmp_path / 'b.wav')


@synth
def test_file_edges(tmp_path, capsys):
    s = Score()
    for n in ('Lead', 'lead', 'x' * 300):
        s.track(n)
        s.new(0, 0.1, 'kl_tri', track=n)
    out = render(s, tmp_path / 'p.wav', stems=True, ring_time=0, rate=48000.0)
    names = [out[n].name.casefold() for n in ('Lead', 'lead', 'x' * 300)]
    assert len(set(names)) == 3 and all(p.exists() for p in out.values())
    assert 'did not write' not in capsys.readouterr().out
    render(s, tmp_path / 'p.wav', stems=True, ring_time=0, solo='Lead')
    assert 'lead_2.wav' in capsys.readouterr().out


@synth
@pytest.mark.parametrize('kw,says', [
    (dict(ringtime=20), "did you mean 'ring_time'"),
    (dict(stem=True), "did you mean 'stems'"),
    (dict(sol='a'), 'no argument'), (dict(loop=3), 'plays once'),
])
def test_arguments_are_not_swallowed(kw, says):
    with pytest.raises(TypeError, match=says):
        render(everything(), **kw)


@synth
def test_more_refusals():
    with pytest.raises(TypeError, match='needs a Score'):
        render(uc(), solo='a')
    for rate in (0, 44100.5):
        with pytest.raises(ValueError, match='whole number'):
            render(uc(), rate=rate)


@synth
def test_a_plot_renders_what_it_shows():
    from klotho import plot
    u = uc()
    assert np.array_equal(render(plot(u), ring_time=0), render(u, ring_time=0))
