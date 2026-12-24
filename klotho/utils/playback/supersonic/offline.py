"""Render to WAV without a browser, through a local ``scsynth``.

The notebook widget plays through the scheduler JavaScript
(``scheduler_core.js`` and ``scheduler_score.js``).  :func:`message_stream`
says the same thing in Python: the same nodes, buses, order and times, for
one pass without looping.  ``tests/test_offline_render.py`` runs both on the
same payloads and compares every message, so a change to one that the other
does not follow fails there.
"""

from __future__ import annotations

import base64
import os
import shutil
import struct
import subprocess
import tempfile
from difflib import get_close_matches
from pathlib import Path

import numpy as np

__all__ = ['render']

_FIRST_PRIVATE_BUS = 48     # keep in step with scheduler_core.js
_CHUNK = 200                # CTRL_ENVELOPE_CHUNK in scheduler_score.js
_SETUP = -0.1               # setup messages come this long before the start


# ---------------------------------------------------------------------------
# What the scheduler sends
# ---------------------------------------------------------------------------

class _Stream:
    def __init__(self, manifest, samples, first_bus):
        self.manifest = manifest
        self.samples = samples
        self.out = []
        self.node = 1000
        self.bus = first_bus
        self.control_bus = 0
        self.buffer = len(samples)
        self.nodes = {}
        self.defs = {}
        self.tracks = None
        self.group = None
        self.stems = []

    def send(self, *message, at=_SETUP):
        self.out.append((at, *message))

    def new_node(self):
        self.node += 1
        return self.node - 1

    def audio_bus(self, width=2):
        first = self.bus
        self.bus += width + (width & 1)
        return first

    # -- the desk ----------------------------------------------------------

    def build_group(self, parent=0, action=0):
        gid = self.new_node()
        self.send('/g_new', gid, action, parent)
        return gid

    def _track(self, score_group, width):
        parent, src, fx = (self.new_node() for _ in range(3))
        track = {'parent': parent, 'src': src, 'fx': fx, 'width': width,
                 'src_bus': self.audio_bus(width),
                 'fx_bus': self.audio_bus(width), 'post_bus': None,
                 'main_sends': []}
        self.send('/g_new', parent, 1, score_group)
        self.send('/g_new', src, 0, parent)
        self.send('/g_new', fx, 3, src)
        return track

    def setup_tracks(self, meta, score_group):
        names = list(meta.get('groups') or [])
        declared = list(names)
        inserts = meta.get('inserts') or {}
        mixer = meta.get('mixer') or {}
        names = list(mixer.get('order') or names)
        strips, sends = mixer.get('strips') or {}, mixer.get('sends') or {}
        key_taps, key_buses = {}, {}
        for k in mixer.get('keys') or ():
            bus = key_buses[k['fx']] = self.audio_bus()
            key_taps.setdefault(k['from'], []).append(
                (k['uid'], bus, 1, k.get('mute') or 0, False))

        spatial = (meta.get('spatial') or {})
        widths = {n: t['width'] for n, t in (spatial.get('tracks') or {}).items()}
        main_width = max([2, *widths.values()])
        tracks = {n: self._track(score_group, widths.get(n, 2)) for n in names}
        tracks['main'] = main = self._track(score_group, main_width)

        for name in [*names, 'main']:
            self._chain(tracks[name], inserts.get(name) or [], key_buses)
        for name in names:
            t = tracks[name]
            self._taps(t, t['fx_bus'], key_taps.get(name, ()))
            if name in strips:
                self._strip(t, strips[name], sends.get(name) or (), tracks)
                continue
            t['router'] = self.new_node()
            self.send('/s_new', _router(t['width']), t['router'], 1,
                      t['parent'], 'inBus', t['fx_bus'],
                      'outBus', main['src_bus'], 'gain', 1.0)

        decoder = self._decoder(spatial, widths, main_width, names)
        if decoder:
            buffer = self.buffer
            self.buffer += 1
            coeffs, stride = decoder['coefficients'], decoder['stride']
            self.send('/b_alloc', buffer, main_width, stride)
            self._fill(buffer, coeffs)
            main['router'] = self.new_node()
            self.send('/s_new', f'__spatialDecode{main_width}', main['router'],
                      1, main['parent'], 'inBus', main['fx_bus'], 'outBus', 0,
                      'bufnum', buffer, 'gain', 1.0)
        elif 'main' in strips:
            self._strip(main, strips['main'], (), tracks)
        else:
            main['router'] = self.new_node()
            self.send('/s_new', '__busRouter', main['router'], 1,
                      main['parent'], 'inBus', main['fx_bus'], 'outBus', 0,
                      'gain', 1.0)
        tracks.setdefault('default', main)
        self.tracks = tracks
        for n in declared:
            tracks[n]['stem_post'] = n not in strips or bool(
                strips[n]['out'] == 'main' and strips[n]['direct'])
        self.stem_names = [n for n in declared if tracks[n]['stem_post']
                           or tracks[n]['main_sends']]

    @staticmethod
    def _decoder(spatial, widths, main_width, names):
        """The headphone fold of the widest array; main's own when tied."""
        order = [n for n in ['main', *names, *widths]
                 if widths.get(n) == main_width]
        if not order:
            return None
        array = spatial['tracks'][order[0]].get('array')
        return ((spatial.get('arrays') or {}).get(array) or {}).get('decoder')

    def _chain(self, track, specs, key_buses):
        if not specs:
            self.send('/s_new', _router(track['width']), self.new_node(), 0,
                      track['fx'], 'inBus', track['src_bus'],
                      'outBus', track['fx_bus'], 'gain', 1.0)
            return
        bus = track['src_bus']
        for i, spec in enumerate(specs):
            last = i == len(specs) - 1
            to = track['fx_bus'] if last else self.audio_bus(track['width'])
            self._stage(track, spec, bus, to, key_buses)
            bus = to

    def _stage(self, track, spec, bus, to, key_buses):
        if 'parallel' in spec:
            self._parallel(track, spec, bus, to, key_buses)
            return
        args = ['inBus', bus, 'outBus', to]
        for k, v in (spec.get('args') or {}).items():
            args += [k, v]
        if spec['uid'] in key_buses:
            args += ['keyBus', key_buses[spec['uid']]]
        self._desk_node(track['fx'], spec['uid'], spec['defName'], args)

    def _parallel(self, track, spec, bus, to, key_buses):
        def branch(chain):
            at = bus
            for s in chain:
                nxt = self.audio_bus()
                self._stage(track, s, at, nxt, key_buses)
                at = nxt
            return at
        if 'mix' in spec:
            dry, wet = (branch(b['chain']) for b in spec['branches'])
            self._desk_node(track['fx'], spec['parallel'], '__klMix', [
                'dryBus', dry, 'wetBus', wet, 'outBus', to,
                'mix', spec['mix']])
            return
        for b in spec['branches']:
            end = branch(b['chain'])
            self._desk_node(track['fx'], b['uid'], '__klSend', [
                'inBus', end, 'outBus', to, 'gain', b['gain'], 'mute', 0])

    def _desk_node(self, group, uid, def_name, args):
        node = self.new_node()
        self.send('/s_new', def_name, node, 1, group, *args)
        self.nodes[uid] = node
        self.defs[uid] = def_name
        return node

    def _taps(self, track, bus, taps):
        for uid, to, gain, mute, to_main in taps:
            via = self.audio_bus() if to_main else to
            self._desk_node(track['parent'], uid, '__klSend', [
                'inBus', bus, 'outBus', via, 'gain', gain, 'mute', mute])
            if to_main:
                node = self.new_node()
                self.send('/s_new', '__busRouter', node, 1, track['parent'],
                          'inBus', via, 'outBus', to, 'gain', 1)
                track['main_sends'].append((via, node))

    def _strip(self, track, strip, sends, tracks):
        post = track['post_bus'] = self.audio_bus()
        self._taps(track, track['fx_bus'], [
            (s['uid'], tracks[s['to']]['src_bus'], s['gain'], s['mute'],
             s['to'] == 'main')
            for s in sends if s['pre']])
        out = tracks[strip['out']]['src_bus'] if strip['out'] else 0
        track['router'] = self._desk_node(
            track['parent'], strip['uid'], '__klStrip', [
                'inBus', track['fx_bus'], 'outBus', out, 'postBus', post,
                *(x for k in ('gain', 'pan', 'width', 'law', 'mute', 'direct')
                  for x in (k, strip[k]))])
        self._taps(track, post, [
            (s['uid'], tracks[s['to']]['src_bus'], s['gain'], 0,
             s['to'] == 'main')
            for s in sends if not s['pre']])

    def setup_stems(self, channel=2):
        for name in self.stem_names:
            t = self.tracks[name]
            for via, node in t['main_sends']:
                self.send('/s_new', '__busRouter', self.new_node(), 3, node,
                          'inBus', via, 'outBus', channel, 'gain', 1)
            self.stems.append((name, channel, t['width']))
            channel += t['width']
            if not t['stem_post']:
                continue
            bus = t['post_bus'] if t['post_bus'] is not None else t['fx_bus']
            self.send('/s_new', _router(t['width']), self.new_node(), 3,
                      t['router'], 'inBus', bus,
                      'outBus', channel - t['width'], 'gain', 1.0)

    # -- curves ------------------------------------------------------------

    def _fill(self, buffer, values):
        for i in range(0, len(values), _CHUNK):
            part = [float(v) for v in values[i:i + _CHUNK]]
            self.send('/b_setn', buffer, i, len(part), *part)

    def setup_curves(self, control, parent):
        table = control['buffer']
        block = control.get('blockSize') or 512
        buffer = self.buffer
        self.buffer += 1
        self.send('/b_alloc', buffer, len(table), 1)
        self._fill(buffer, table)
        group = self.build_group(parent)
        curves = []
        for d in control['descriptors']:
            bus = self.control_bus
            self.control_bus += 1
            first = d.get('startFrame', d['blockIndex'] * block)
            self.send('/c_set', bus, float(table[first]))
            curves.append({**d, 'bus': bus, 'group': group, 'buffer': buffer,
                           'first': first,
                           'frames': d.get('numFrames', block),
                           'ids': {t['id']: t['startTime']
                                   for t in reversed(d['targets'])}})
        return curves

    def curve(self, c):
        name = '__klEnvSmooth' if c.get('smooth') else '__klEnvCtrl'
        self.send('/s_new', name, self.new_node(), 0, c['group'],
                  'bufnum', c['buffer'], 'bus', c['bus'], 'dur', c['dur'],
                  'startFrame', c['first'], 'numFrames', c['frames'],
                  at=c['start'])
        if c.get('smooth'):
            for t in c['targets']:
                if t['id'] in self.nodes:
                    for param in c['pfields']:
                        self.send('/n_map', self.nodes[t['id']], param,
                                  c['bus'], at=c['start'])

    # -- events ------------------------------------------------------------

    def _pfields(self, event):
        out = {}
        for k, v in (event.get('pfields') or {}).items():
            if isinstance(v, str):
                if not (k.startswith('buf') and v in self.samples):
                    continue
                v = self.samples[v]
            if v is not None:
                out[k] = v
        return out

    def _route(self, event, pfields):
        if self.tracks is None:
            return self.group
        track = self.tracks.get(event.get('group') or 'default',
                                self.tracks['default'])
        pfields['out'] = track['src_bus'] + (event.get('speakerLane') or 0)
        return track['src']

    def _release(self, event, node, name):
        dur = event.get('dur')
        if (event.get('releaseAfter') and dur and dur > 0
                and 'gate' in (self.manifest.get(name) or {})):
            self.send('/n_set', node, 'gate', 0, at=event['start'] + dur)

    def event(self, e, curves):
        kind, start = e['type'], e['start']
        if kind == 'new':
            if e['defName'] == '__rest__':
                return
            name = e['defName']
            if not name or name == 'sonic-pi-beep':
                name = 'kl_tri'
            node = self.new_node()
            pf = self._pfields(e)
            target = self._route(e, pf)
            self.send('/s_new', name, node, 0, target,
                      *(x for kv in pf.items() for x in kv), at=start)
            self.nodes[e['id']], self.defs[e['id']] = node, name
            self._release(e, node, name)
        else:
            node = self.nodes.get(e['id'])
            if node is None:
                return
            name = self.defs[e['id']]
            if kind == 'release':
                if 'gate' in (self.manifest.get(name) or {}):
                    self.send('/n_set', node, 'gate', 0, at=start)
                return
            pf = self._pfields(e)
            self._route(e, pf)
            self.send('/n_set', node, *(x for kv in pf.items() for x in kv),
                      at=start)
            self._release(e, node, name)
        for c in curves:
            begins = c['ids'].get(e['id'])
            if begins is None or c.get('smooth'):
                continue
            if kind == 'set' and abs(begins - start) > 1e-6:
                continue
            for param in c['pfields'] or ['amp']:
                self.send('/n_map', node, param, c['bus'],
                          at=begins if begins > start + 1e-9 else start)


def _router(width):
    return '__busRouter' if width == 2 else f'__busRouter{width}'


def message_stream(events, meta=None, control_data=None, *, manifest=None,
                   samples=None, stems=False):
    """Everything the scheduler would send for one pass over a payload.

    Returns ``(messages, stem_layout)``: messages are ``(seconds, address,
    *args)`` in sending order, with setup before 0; the layout is
    ``[(track, first output channel, width), ...]``.
    """
    if manifest is None:
        from klotho.thetos.instruments._shared import load_ss_manifest
        manifest = load_ss_manifest()
    meta = meta or {}
    first_bus = _FIRST_PRIVATE_BUS
    if stems:
        # Stems sit on the hardware outputs, which must stay below the
        # private buses. The browser has room for 15; here the floor moves.
        wide = {n: t['width'] for n, t in
                ((meta.get('spatial') or {}).get('tracks') or {}).items()}
        outs = 2 + sum(wide.get(n, 2) for n in meta.get('groups') or ())
        first_bus = max(first_bus, outs + (outs & 1))
    s = _Stream(manifest, samples or {}, first_bus)
    s.group = s.build_group()
    if any(meta.get(k) is not None
           for k in ('groups', 'inserts', 'spatial', 'mixer')):
        s.setup_tracks(meta, s.group)
        if stems:
            s.setup_stems()
    curves = []
    if (control_data or {}).get('descriptors'):
        curves = s.setup_curves(control_data, s.group)
    plan = [(e['start'], s.event, (e, curves)) for e in events]
    plan += [(c['start'], s.curve, (c,)) for c in curves]
    plan.sort(key=lambda x: x[0])
    for _, act, args in plan:
        act(*args)
    return s.out, s.stems


# ---------------------------------------------------------------------------
# scsynth
# ---------------------------------------------------------------------------

_USUAL_PLACES = (
    '/Applications/SuperCollider.app/Contents/Resources/scsynth',
    '/Applications/SuperCollider/SuperCollider.app/Contents/Resources/scsynth',
    r'C:\Program Files\SuperCollider\scsynth.exe',
)


def find_scsynth():
    """Path of the ``scsynth`` program, or a ``RuntimeError`` saying how to
    get one.  The environment variable ``SCSYNTH`` wins."""
    for place in (os.environ.get('SCSYNTH'), shutil.which('scsynth'),
                  *_USUAL_PLACES):
        if place and Path(place).exists():
            return str(place)
    raise RuntimeError(
        "render() needs SuperCollider's sound server, scsynth, and found "
        "none. Install SuperCollider (supercollider.github.io), or set the "
        "environment variable SCSYNTH to the path of the program. Without "
        "it, play(..., record=True) records in the browser.")


def _padded(b):
    return b + b'\0' * (-len(b) % 4)


def _osc(message):
    addr, *args = message
    tags, data = ',', b''
    for a in args:
        if isinstance(a, bytes):
            tags += 'b'
            data += struct.pack('>i', len(a)) + _padded(a)
        elif isinstance(a, str):
            tags += 's'
            data += _padded(a.encode() + b'\0')
        elif isinstance(a, (bool, int, np.integer)):
            tags += 'i'
            data += struct.pack('>i', int(a))
        else:
            tags += 'f'
            data += struct.pack('>f', float(a))
    return _padded(addr.encode() + b'\0') + _padded(tags.encode() + b'\0') + data


def _score_file(messages, seconds):
    """The non-realtime command file: bundles in time order, the last one
    marking the end."""
    ordered = sorted(messages, key=lambda m: max(m[0], 0.0))
    out = []
    for at, *message in [*ordered, (seconds, '/c_set', 0, 0)]:
        m = _osc(message)
        bundle = (b'#bundle\0' + struct.pack('>Q', int(max(at, 0.0) * 2 ** 32))
                  + struct.pack('>i', len(m)) + m)
        out.append(struct.pack('>i', len(bundle)) + bundle)
    return b''.join(out)


def _run_scsynth(messages, seconds, channels, rate, folder):
    """Render into *folder*; returns the samples as ``(frames, channels)``,
    read from disk as they are used."""
    folder = Path(folder)
    (folder / 'score.osc').write_bytes(_score_file(messages, seconds))
    # Headerless, because a WAV file ends at 4 GB, which forty stems reach in
    # four and a half minutes.
    out = folder / 'out.raw'
    run = subprocess.run(
        [find_scsynth(), '-N', 'score.osc', '_', out.name, str(rate), 'RAW',
         'float', '-o', str(channels), '-i', '0', '-a', '4096', '-c', '16384',
         '-z', '128', '-w', '1024', '-b', '4096', '-n', '65536',
         '-d', '4096', '-m', '262144'],
        cwd=folder, capture_output=True, text=True, errors='replace')
    log = (run.stdout or '') + (run.stderr or '')
    # A message to a note that has already ended is ordinary; every other
    # complaint means something is missing from the file.
    bad = [ln.strip() for ln in log.splitlines()
           if ('FAILURE' in ln or 'not installed' in ln)
           and not ('Node' in ln and 'not found' in ln)]
    if bad:
        hint = (" The missing sound units are in the 'sc3-plugins' add-on for "
                "SuperCollider." if 'not installed' in ' '.join(bad) else "")
        raise RuntimeError(f"scsynth could not play everything: "
                           f"{'; '.join(dict.fromkeys(bad[:4]))}.{hint}")
    if run.returncode or not out.exists() or not out.stat().st_size:
        raise RuntimeError(f"scsynth stopped with an error:\n{log[-1500:]}")
    return np.memmap(out, dtype=np.float32, mode='r').reshape(-1, channels)


# ---------------------------------------------------------------------------
# render()
# ---------------------------------------------------------------------------

def _check_arguments(obj, kwargs):
    """Refuse what render() would otherwise ignore without a word."""
    from klotho.thetos.composition.score import Score
    is_score = isinstance(obj, Score)
    if kwargs.pop('loop', False):
        raise TypeError("render() plays once and takes no loop=; repeat the "
                        "music in the score")
    if kwargs.pop('record', False):
        raise TypeError("render() always writes; record= belongs to play()")
    if 'solo' in kwargs and not is_score:
        raise TypeError("solo= needs a Score with tracks")
    own = ('path', 'stems', 'ring_time', 'rate', 'solo', 'start_time')
    for name in kwargs:
        # For a chord or a scale any other name is a setting of the
        # instrument; dur= and inst= are ignored by a Score, as in play().
        if name in own or (is_score and name in ('dur', 'inst')):
            continue
        close = get_close_matches(name, own, 1, 0.75)
        if close or is_score:
            raise TypeError(f"render() has no argument {name!r}" + (
                f"; did you mean {close[0]!r}?" if close else ""))


def _payload(obj, kwargs):
    from klotho.chronos.temporal_units.temporal import (
        TemporalBlock, TemporalUnitSequence,
    )
    from klotho.thetos.composition.compositional import CompositionalUnit
    from klotho.thetos.composition.score import Score
    from klotho.utils.playback.supersonic import converters as c
    if isinstance(obj, Score):
        p = c.convert_score_to_sc_events(obj, **kwargs)
        return p['events'], p['meta'], p['control_data']
    if isinstance(obj, (CompositionalUnit, TemporalUnitSequence, TemporalBlock)):
        p = c.convert_to_sc_payload(obj, **kwargs)
        return p['events'], None, p['control_data']
    return c.convert_to_sc_events(obj, **kwargs), None, None


def render(obj, path=None, *, stems=False, ring_time=5, rate=48000, **kwargs):
    """Render anything ``play`` can play to a WAV file, without a browser.

    The sound is made by the same SynthDefs, mixer and timing as in the
    notebook, by a ``scsynth`` on this computer (part of SuperCollider),
    usually much faster than it plays.

    Parameters
    ----------
    obj : object
        A ``Score``, a unit, a chord: whatever ``play`` accepts.
    path : str or Path, optional
        Where to write, as 32-bit float WAV.  Without it nothing is written
        and the samples are returned.
    stems : bool, default=False
        For a ``Score``: also one file for each track that goes to
        ``main``, in a folder beside *path* (``piece.wav`` and
        ``piece_stems/lead.wav``).  All have the same length and added
        together are what enters ``main``.  The stem of a track with a
        speaker array has one channel for each speaker.
    ring_time : float, default=5
        Seconds kept after the last note, for tails.
    rate : int, default=48000
        Samples per second.
    **kwargs
        As for ``play``, e.g. ``solo='lead'``, ``dur=2``, except ``loop``.

    Returns
    -------
    Path, or dict of Path
        What was written.  With ``stems``, a dict from ``'main'`` and the
        track names to paths.  Notes on no track of their own are in
        ``'untracked'``.
    numpy.ndarray, or dict of numpy.ndarray
        Without *path*: the samples as ``(channels, frames)``.

    Raises
    ------
    RuntimeError
        When there is no ``scsynth``, or it could not play something.

    Examples
    --------
    >>> render(score, 'piece.wav')
    >>> render(score, 'piece.wav', stems=True, ring_time=12)
    >>> audio = render(chord, dur=2)
    """
    from klotho.utils.playback._helpers import convert_numpy_types
    from klotho.utils.playback._sc_validate import (
        validate_sc_events, validate_sc_meta, warn_unknown_event_groups,
    )
    from klotho.utils.playback.supersonic.engine import (
        _INFRA_SYNTHDEFS, _load_all_synthdef_assets, needed_synthdefs,
    )
    from klotho.utils.playback.supersonic.samples import sample_bytes_b64

    from klotho.semeios.visualization._dispatch import KlothoPlot
    if isinstance(obj, KlothoPlot):
        obj = obj._obj
    if not float(rate).is_integer() or not 1000 <= rate <= 768000:
        raise ValueError(f"rate is a whole number of samples per second, such "
                         f"as 44100 or 48000; got {rate!r}")
    rate = int(rate)
    _check_arguments(obj, kwargs)
    if path is not None:
        path = Path(path).expanduser()
        if path.suffix.lower() != '.wav':
            path = path.with_name(path.name + '.wav')
        if is_curve_table(path):
            raise FileExistsError(
                f"{path} holds the curves that Score.write stored beside "
                f"{path.with_suffix('.json').name}; choose another name")
    find_scsynth()
    events, meta, control = _payload(obj, kwargs)
    events, meta = convert_numpy_types(events), convert_numpy_types(meta or {})
    if not events:
        raise ValueError("there is nothing to render: no notes")
    validate_sc_events(events)
    if meta:
        validate_sc_meta(meta)
        warn_unknown_event_groups(events, meta)
    if stems and not meta.get('groups'):
        raise ValueError("stems=True needs a Score with tracks")

    if stems:
        _own_track_for_loose_notes(events, meta)

    used = {v for e in events for k, v in (e.get('pfields') or {}).items()
            if isinstance(v, str) and k.startswith('buf')}
    samples = {name: i for i, name in enumerate(sorted(used))}
    messages, layout = message_stream(events, meta, control, samples=samples,
                                      stems=stems)

    assets = _load_all_synthdef_assets()
    names = needed_synthdefs(events, meta, control) | _INFRA_SYNTHDEFS
    unknown = sorted(n for n in names if n not in assets)
    if unknown:
        raise ValueError(f"no such SynthDef: {', '.join(map(repr, unknown))}")
    head = [(_SETUP, '/d_recv', base64.b64decode(assets[n]))
            for n in sorted(names)]
    end = max(e['start'] + (e.get('dur') or 0) for e in events)
    channels = 2 + sum(w for _, _, w in layout)
    with tempfile.TemporaryDirectory() as folder:
        for name, number in samples.items():
            file = f'sample{number}.wav'
            (Path(folder) / file).write_bytes(
                base64.b64decode(sample_bytes_b64(name)))
            head.append((_SETUP, '/b_allocRead', number, file))
        audio = _run_scsynth(head + messages, end + ring_time, channels, rate,
                             folder)
        parts = {'main': slice(0, 2)}
        for name, first, width in layout:
            parts[name] = slice(first, first + width)
        if path is None:
            got = {name: np.array(audio[:, s].T) for name, s in parts.items()}
            del audio               # Windows cannot delete a mapped file
            return got if stems else got['main']
        written = _write(path, parts, audio, rate)
        del audio
    return written if stems else path


def _write(path, parts, audio, rate):
    import scipy.io.wavfile as wavfile
    path.parent.mkdir(parents=True, exist_ok=True)
    folder = path.with_name(path.stem + '_stems')
    written, taken = {}, set()
    for name, channels in parts.items():
        to = path
        if name != 'main':
            folder.mkdir(exist_ok=True)
            base = n = _file_name(name)
            k = 2
            while n.casefold() in taken:    # Lead and lead are one file on a Mac
                n, k = f'{base}_{k}', k + 1
            taken.add(n.casefold())
            to = folder / f'{n}.wav'
        wavfile.write(to, rate, np.array(audio[:, channels]))
        written[name] = to
    if len(parts) > 1:
        old = sorted(f.name for f in folder.glob('*.wav')
                     if f.stem.casefold() not in taken)
        if old:
            print(f"Klotho FYI: {folder} also holds files this render did not "
                  f"write: {', '.join(old)}")
    return written


def _file_name(track):
    name = ''.join(ch if ch.isalnum() or ch in ' -_.' else '_' for ch in track)
    return name[:60] or '_'


def _own_track_for_loose_notes(events, meta):
    """Give notes that play straight on main a track, so they get a stem.

    The way through an empty track changes nothing about their sound.
    """
    tracks = meta['groups']
    if 'main' in ((meta.get('spatial') or {}).get('tracks') or {}):
        return                      # they are placed on main's own speakers
    loose = [e for e in events if e['type'] == 'new'
             and e.get('defName') != '__rest__'
             and e.get('group') not in tracks]
    if not loose:
        return
    name = 'untracked'
    while name in tracks:
        name += '_'
    for e in events:
        if e.get('group') not in tracks:
            e['group'] = name
    tracks.append(name)
    if (meta.get('mixer') or {}).get('order') is not None:
        meta['mixer']['order'].append(name)


def is_curve_table(path):
    """True for the ``.wav`` ``Score.write`` keeps its curves in, which is
    one channel at 44.1 kHz beside a ``.json`` of the same name."""
    path = Path(path)
    if not path.with_suffix('.json').exists():
        return False
    return _wav_shape(path) == (1, 44100)


def _wav_shape(path):
    """``(channels, rate)`` of a WAV file, or ``None``."""
    try:
        with open(path, 'rb') as f:
            head = f.read(64)
        at = head.index(b'fmt ')
        return struct.unpack('<HI', head[at + 10:at + 16])
    except (OSError, ValueError, struct.error):
        return None
