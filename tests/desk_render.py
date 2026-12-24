"""Render a score offline through the real scheduler and a real scsynth.

Helper for the desk tests, not a test module.  ``stream(score)`` runs
Klotho's own scheduler JavaScript under Node and returns what it sends;
``render(score)`` plays that stream through ``scsynth`` in non-realtime mode
and returns the audio.  Nothing in between re-implements the routing.
"""
import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from klotho.thetos.instruments._shared import load_ss_manifest
from klotho.utils.playback._helpers import convert_numpy_types
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_events,
)
from klotho.utils.playback.supersonic.engine import (
    _INFRA_SYNTHDEFS, _load_all_synthdef_assets, needed_synthdefs,
    serialize_control_data,
)

PROBE = Path(__file__).parent / 'fixtures' / 'desk_stream_probe.mjs'
HAS_NODE = shutil.which('node') is not None
HAS_SCSYNTH = shutil.which('scsynth') is not None
RATE = 48000


def stream(score, ring=5, loop=False, stems=False, **kw):
    """``(result, defs)`` of playing *score*: the probe's output and the
    names of the SynthDefs its page would be sent."""
    p = convert_score_to_sc_events(score, **kw)
    payload = convert_numpy_types({
        'events': p['events'], 'meta': p['meta'],
        'controlData': serialize_control_data(p['control_data']),
        'manifest': load_ss_manifest(), 'ringTime': ring, 'loop': loop,
        'stemTaps': stems})
    run = subprocess.run(['node', str(PROBE)], input=json.dumps(payload),
                         capture_output=True, text=True, check=True)
    defs = needed_synthdefs(p['events'], p['meta'], p['control_data'])
    return json.loads(run.stdout), defs | _INFRA_SYNTHDEFS


def _s(x):
    b = x.encode() + b'\0'
    return b + b'\0' * (-len(b) % 4)


def osc(addr, args):
    tags, data = ',', b''
    for a in args:
        if isinstance(a, bytes):
            tags += 'b'
            data += struct.pack('>i', len(a)) + a + b'\0' * (-len(a) % 4)
        elif isinstance(a, str):
            tags += 's'
            data += _s(a)
        elif isinstance(a, int):
            tags += 'i'
            data += struct.pack('>i', a)
        else:
            tags += 'f'
            data += struct.pack('>f', a)
    return _s(addr) + _s(tags) + data


def nrt(messages, seconds, channels=2, folder=None):
    """Play ``[(time, addr, *args), ...]``; returns ``(channels, frames)``."""
    out = b''
    order = sorted(enumerate(messages), key=lambda x: (max(x[1][0], 0.0), x[0]))
    for _, (t, addr, *args) in [*order, (0, (seconds, '/c_set', 0, 0))]:
        stamp = int(max(t, 0.0) * 2 ** 32)
        m = osc(addr, args)
        b = b'#bundle\0' + struct.pack('>QI', stamp, len(m)) + m
        out += struct.pack('>i', len(b)) + b
    with tempfile.TemporaryDirectory(dir=folder) as d:
        d = Path(d)
        (d / 'in.osc').write_bytes(out)
        run = subprocess.run(
            ['scsynth', '-N', 'in.osc', '_', 'out.wav', str(RATE), 'WAV',
             'float', '-o', str(channels), '-i', '0', '-a', '1024', '-z',
             '128', '-w', '256', '-m', '262144', '-n', '4096'],
            cwd=d, capture_output=True, text=True)
        log = run.stdout + run.stderr
        bad = [ln for ln in log.splitlines() if 'FAILURE' in ln
               and 'not found' not in ln]
        assert run.returncode == 0 and not bad, log[-2000:]
        import warnings
        import scipy.io.wavfile as wavfile
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')     # scsynth's PEAK chunk
            _, audio = wavfile.read(d / 'out.wav')
    return np.atleast_2d(audio.T).astype(float)


def render(score, seconds=None, ring=1, loop=False, stems=False, **kw):
    """The audio of *score* as ``(channels, frames)`` at 48 kHz.

    With ``stems=True`` channels 2.. are the stem pairs, in the order of the
    returned layout: ``audio, layout``.
    """
    result, defs = stream(score, ring=ring, loop=loop, stems=stems, **kw)
    assert result['error'] is None, result['error']
    import base64
    assets = _load_all_synthdef_assets()
    # An allpass-free reload of the page: every def before anything else.
    msgs = [(-1.0, '/d_recv', base64.b64decode(assets[n])) for n in sorted(defs)]
    skip = ('/sync',)
    msgs += [tuple(m) for m in result['messages'] if m[1] not in skip]
    if seconds is None:
        seconds = score.end - min(score.start, 0) + ring
    layout = result['stems'] or []
    audio = nrt(msgs, seconds, channels=2 + 2 * len(layout))
    return (audio, layout) if stems else audio
