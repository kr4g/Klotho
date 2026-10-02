"""Binaural stems, measured: the stems sum to the mix, and travel moves
the speakers by the predicted number of samples.

Nothing here reads the routing code to decide what is true.  A real score
is lowered by ``converters.py``; the REAL ``scheduler_core.js`` /
``scheduler_score.js`` build the topology (``tests/fixtures/
binaural_stems_probe.mjs``, scenario ``nrt``); every OSC message they send
is written to an NRT score file and rendered by ``scsynth -N``; NumPy
measures the audio.  The expected values are hand arithmetic from the
geometry written in the test.

The geometry (feet, listener at the centroid = origin, facing north, ears
at x = -/+ 0.29, c = 1125 ft/s)::

    A (10, 0)    d_c = 10   right ear  9.71   left ear 10.29
    B (50, 0)    d_c = 50   right ear 49.71   left ear 50.29
    C (-10, 0)   d_c = 10   right ear 10.29   left ear  9.71
    D (-50, 0)   d_c = 50   right ear 50.29   left ear 49.71

so at the right ear B arrives ``travel * 40 / 1125`` s after A, and A's
left ear is ``0.58 / 1125`` s = 24.7 samples behind its right ear at ANY
travel.  ``DelayN`` truncates the delay to whole samples, so every
expectation is ``+/- 1``.

Skipped without ``node``, ``scsynth`` (at its absolute path -- it is not
on PATH on this machine) or Supriya (which compiles the two probe defs).
"""

import json
import math
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.thetos import SpeakerArray
from klotho.thetos.composition.score import Score
from klotho.topos.collections.sequences import Pattern
from klotho.utils.playback.supersonic import registry
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_events,
)
from klotho.utils.playback.supersonic.engine import (
    _load_all_synthdef_assets, needed_stem_decoders, needed_synthdefs,
)

_ROOT = Path(__file__).parent.parent
_PROBE = Path(__file__).parent / "fixtures" / "binaural_stems_probe.mjs"
SCSYNTH = Path("/Applications/SuperCollider.app/Contents/Resources/scsynth")
SR = 48000
C = 1125.0

pytestmark = [
    pytest.mark.skipif(shutil.which("node") is None, reason="node not available"),
    pytest.mark.skipif(not SCSYNTH.is_file(), reason="scsynth not installed"),
]

try:
    import supriya  # noqa: F401
    HAVE_SUPRIYA = True
except ImportError:                      # pragma: no cover - env-dependent
    HAVE_SUPRIYA = False

IMPULSE = "ktest_impulse"
TONE = "ktest_tone"


# ---------------------------------------------------------------- defs


def _compile_probe_defs():
    """Two one-channel defs: a single-sample impulse (so an arrival is one
    sample) and a short decaying tone (so the sum check sees a signal with
    memory in the filters)."""
    from supriya import SynthDefBuilder, ugens
    with SynthDefBuilder(out=0, amp=1.0) as b:
        ugens.Out.ar(bus=b['out'],
                     source=ugens.Impulse.ar(frequency=0) * b['amp'])
    impulse = b.build(name=IMPULSE).compile()
    with SynthDefBuilder(out=0, amp=0.5, freq=330.0) as b:
        env = ugens.Line.ar(start=1.0, stop=0.0, duration=0.3, done_action=2)
        ugens.Out.ar(bus=b['out'],
                     source=ugens.SinOsc.ar(frequency=b['freq']) * env * b['amp'])
    tone = b.build(name=TONE).compile()
    return {IMPULSE: bytes(impulse), TONE: bytes(tone)}


@pytest.fixture(scope='module')
def probe_defs():
    if not HAVE_SUPRIYA:
        pytest.skip("supriya not installed")
    blobs = _compile_probe_defs()
    registry.register_compiled(IMPULSE, blobs[IMPULSE],
                               {'out': 0, 'amp': 1.0}, kind='inst')
    registry.register_compiled(TONE, blobs[TONE],
                               {'out': 0, 'amp': 0.5, 'freq': 330.0}, kind='inst')
    try:
        yield blobs
    finally:
        registry.clear_runtime()


# --------------------------------------------------------------- score


def line_array():
    return SpeakerArray.from_positions(
        {'A': (10.0, 0.0), 'B': (50.0, 0.0), 'C': (-10.0, 0.0),
         'D': (-50.0, 0.0)}, name='LINE')


def the_score():
    """Four impulses, one per speaker, half a second apart (every onset a
    multiple of 64 samples, so a voice starts on its own block), beside a
    stereo track of four tones."""
    s = Score().track('array', speakers=line_array()).track('keys')
    hits = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=120,
              inst=IMPULSE)
    hits.set(hits.leaves, speaker=Pattern(['A', 'B', 'C', 'D']))
    tones = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=120,
               inst=TONE)
    s.add(hits, name='hits', track='array')
    s.add(tones, name='tones', track='keys')
    return s


# ----------------------------------------------------- OSC + rendering


def _pad(b):
    return b + b'\0' * (-len(b) % 4)


def _osc_message(addr, args):
    tags = ','
    body = b''
    for a in args:
        if isinstance(a, bool):
            a = int(a)
        if isinstance(a, int):
            tags += 'i'
            body += struct.pack('>i', a)
        elif isinstance(a, float):
            tags += 'f'
            body += struct.pack('>f', a)
        elif isinstance(a, str):
            tags += 's'
            body += _pad(a.encode() + b'\0')
        elif isinstance(a, (bytes, bytearray)):
            tags += 'b'
            body += struct.pack('>i', len(a)) + _pad(bytes(a))
        else:
            raise TypeError(f'cannot encode {a!r}')
    return _pad(addr.encode() + b'\0') + _pad(tags.encode() + b'\0') + body


def _osc_bundle(seconds, messages):
    tag = int(round(seconds * (1 << 32)))
    out = b'#bundle\0' + struct.pack('>Q', tag)
    for m in messages:
        out += struct.pack('>i', len(m)) + m
    return out


def _nrt_score(log, defs, end_seconds):
    """The probe's message log as an NRT score: defs first, then every
    untimed send at t=0 in order, then the timed bundles in time order,
    then a final message that fixes the render length."""
    setup = [_osc_message('/d_recv', [blob]) for blob in defs.values()]
    timed = []
    for m in log:
        if m['k'] == 'send':
            setup.append(_osc_message(m['msg'][0], m['msg'][1:]))
        elif m['k'] == 'bundle':
            timed.append((float(m['ntp']), _osc_message(m['addr'], m['args'])))
    timed.sort(key=lambda t: t[0])
    chunks = [_osc_bundle(0.0, setup)]
    for t, msg in timed:
        chunks.append(_osc_bundle(t, [msg]))
    chunks.append(_osc_bundle(end_seconds, [_osc_message('/c_set', [0, 0.0])]))
    return b''.join(struct.pack('>i', len(c)) + c for c in chunks)


def _render(tmp_path, tag, payload, blobs, binaural, outs=6):
    pfile = tmp_path / f'{tag}_payload.json'
    pfile.write_text(json.dumps(payload))
    mfile = tmp_path / f'{tag}_manifest.json'
    mfile.write_text(json.dumps({IMPULSE: {'out': 0, 'amp': 1.0},
                                 TONE: {'out': 0, 'amp': 0.5, 'freq': 330.0}}))
    argv = ['node', str(_PROBE), 'nrt', '--payload', str(pfile),
            '--manifest', str(mfile)]
    if binaural:
        argv.append('--binaural')
    proc = subprocess.run(argv, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    probe = json.loads(proc.stdout)
    assert 'error' not in probe, probe.get('error')

    needed = needed_synthdefs(payload['events'], payload['meta']) \
        | needed_stem_decoders(payload['meta']) | {'__busRouter'}
    assets = _load_all_synthdef_assets()
    defs = {}
    for name in sorted(needed):
        if name in blobs:
            defs[name] = blobs[name]
        else:
            import base64
            defs[name] = base64.b64decode(assets[name])

    osc = tmp_path / f'{tag}.osc'
    wav = tmp_path / f'{tag}.wav'
    osc.write_bytes(_nrt_score(probe['log'], defs, end_seconds=2.5))
    cmd = [str(SCSYNTH), '-N', str(osc), '_', str(wav), str(SR), 'WAV',
           'float', '-o', str(outs), '-i', '0']
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert wav.exists(), proc.stdout[-2000:] + proc.stderr[-2000:]
    from scipy.io import wavfile
    rate, data = wavfile.read(str(wav))
    assert rate == SR
    return np.asarray(data, dtype=np.float64), probe


def _db(x):
    return 20.0 * math.log10(max(float(x), 1e-30))


# --------------------------------------------------------------- tests


@pytest.fixture(scope='module')
def renders(tmp_path_factory, probe_defs):
    """Three renders of the same score: binaural stems at full travel,
    binaural stems at 3 %, and plain stems (the control)."""
    tmp = tmp_path_factory.mktemp('nrt')
    score = the_score()
    out = {}
    for tag, travel, binaural in (('full', 1.0, True), ('close', 0.03, True),
                                  ('plain', 1.0, False)):
        payload = convert_score_to_sc_events(score, travel=travel)
        out[tag] = _render(tmp, tag, payload, probe_defs, binaural)
    return out


class TestStemsSumToTheMix:
    LIMIT_DB = -90.0

    def test_binaural_stems_sum_to_the_mix(self, renders):
        """Mix on channels 0/1, the array stem on 2/3, the keys stem on
        4/5: |mix - (array + keys)| stays below -90 dBFS at every sample
        while the mix itself peaks well above it."""
        audio, probe = renders['full']
        assert [e['name'] for e in probe['layout']] == ['array', 'keys']
        assert all(e.get('decoded') for e in probe['layout'])
        mix = audio[:, 0:2]
        stems = audio[:, 2:4] + audio[:, 4:6]
        residual = np.max(np.abs(mix - stems))
        assert _db(np.max(np.abs(mix))) > -20.0
        assert _db(residual) < self.LIMIT_DB, _db(residual)

    def test_each_stem_is_its_own_track(self, renders):
        audio, _ = renders['full']
        array_stem = audio[:, 2:4]
        keys_stem = audio[:, 4:6]
        assert _db(np.max(np.abs(array_stem))) > -20.0
        assert _db(np.max(np.abs(keys_stem))) > -20.0
        assert _db(np.max(np.abs(array_stem - keys_stem))) > -20.0

    def test_the_stereo_track_decodes_on_lanes_0_and_1(self, renders):
        """The keys stem is binaural too: the tone was summed into lane 0
        (speaker A, hard right), so its right ear leads its left by 24.7
        samples and the left is quieter.  A plain stereo tap would have
        put the tone in the left channel alone."""
        audio, _ = renders['full']
        keys = audio[:, 4:6]
        window = keys[0:24000]            # the first tone
        r_on = int(np.argmax(np.abs(window[:, 1]) > 1e-4))
        l_on = int(np.argmax(np.abs(window[:, 0]) > 1e-4))
        assert abs((l_on - r_on) - 25) <= 1, (l_on, r_on)
        assert np.max(np.abs(window[:, 0])) < np.max(np.abs(window[:, 1]))

    def test_plain_stems_do_not_sum_to_the_mix(self, renders):
        """The control: the same check on the plain stems must FAIL, because
        a plain tap of the 4-wide track carries lanes 0-1 undecoded while
        the mix is the fold.  This is the test's own red run."""
        audio, probe = renders['plain']
        assert not any(e.get('decoded') for e in probe['layout'])
        mix = audio[:, 0:2]
        stems = audio[:, 2:4] + audio[:, 4:6]
        assert _db(np.max(np.abs(mix - stems))) > -40.0


def _arrival(ch, start, length=24000, thresh=1e-6):
    """First sample above the threshold inside the voice's own window,
    relative to the voice's onset."""
    seg = np.abs(ch[start:start + length])
    idx = np.flatnonzero(seg > thresh)
    assert idx.size, 'no signal in the window'
    return int(idx[0])


class TestTravelMovesTheSpeakers:
    """Measured on the decoded array stem (channels 2 = left, 3 = right)."""

    ONSETS = {'A': 0, 'B': 24000, 'C': 48000, 'D': 72000}

    def _arrivals(self, audio, ear):
        col = 2 + ear
        return {k: _arrival(audio[:, col], v) for k, v in self.ONSETS.items()}

    def test_full_travel_b_arrives_1707_samples_after_a(self, renders):
        """(49.71 - 9.71) / 1125 * 48000 = 1706.67 samples at the right ear."""
        audio, _ = renders['full']
        r = self._arrivals(audio, ear=1)
        assert abs((r['B'] - r['A']) - 1707) <= 1, r

    def test_three_percent_b_arrives_51_samples_after_a(self, renders):
        """0.03 * 40 / 1125 * 48000 = 51.2 samples."""
        audio, _ = renders['close']
        r = self._arrivals(audio, ear=1)
        assert abs((r['B'] - r['A']) - 51) <= 1, r

    @pytest.mark.parametrize('tag', ['full', 'close'])
    def test_the_itd_is_the_same_at_every_travel(self, renders, tag):
        """A (hard right): left ear 0.58 ft further = 24.7 samples later.
        C (hard left): the mirror image."""
        audio, _ = renders[tag]
        l = self._arrivals(audio, ear=0)
        r = self._arrivals(audio, ear=1)
        assert abs((l['A'] - r['A']) - 25) <= 1, (l, r)
        assert abs((r['C'] - l['C']) - 25) <= 1, (l, r)

    def test_travel_leaves_the_near_speaker_alone(self, renders):
        """A has no travel to scale: its arrival is the same in both
        renders (9.71 / 1125 * 48000 = 414.3 samples after onset)."""
        full, _ = renders['full']
        close, _ = renders['close']
        a_full = _arrival(full[:, 3], 0)
        a_close = _arrival(close[:, 3], 0)
        assert a_full == a_close
        assert abs(a_full - 414) <= 1, a_full
