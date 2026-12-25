"""Turn a score's desk into scheduler metadata and control curves.

Two halves, both called by ``converters``:

* :func:`mixer_meta` -- what the scheduler builds before the first note:
  ``meta['mixer']`` (strips, sends, side inputs, build order) and the insert
  chains with parallel sections.
* :func:`mixer_curves` -- everything that moves, as control-envelope
  descriptors plus the ``set`` events that hook a long-lived node to one.

A score that uses none of it produces nothing here, so its payload is the
same as before this module existed.

Payload
-------
``meta['mixer']``::

    {"order":  [channel, ...],            # without main; feeders first
     "strips": {channel: {"uid", "out", "gain", "pan", "width", "law",
                          "mute", "direct"}},
     "sends":  {channel: [{"uid", "to", "gain", "mute", "pre"}, ...]},
     "keys":   [{"uid", "from", "fx", "mute"}, ...]}

A channel without a strip keeps the plain router.  In ``meta['inserts']`` a
parallel section stands where an insert would::

    {"parallel": uid, "mix": m, "branches": [{"chain": [...]}, ...]}
    {"parallel": uid, "branches": [{"uid", "gain", "chain": [...]}, ...]}
"""

from __future__ import annotations

import math

import numpy as np

from klotho.dynatos.envelopes import Envelope
from klotho.thetos.composition.mixer import (
    NEUTRAL,
    Desk,
    Parallel,
    curve_number,
    is_moving,
    iter_effects,
    iter_sections,
    knob,
    needs_strip,
    warn_idle_tracks,
)
from klotho.thetos.instruments._shared import load_ss_manifest, setting_kind

# The control synths step or read their table at this spacing at the coarsest.
_FRAME_SECONDS = 0.03
_MIN_FRAMES = 512
_MAX_FRAMES = 65536

_KEYED_BY_DEFAULT = -1.0


def strip_uid(name):
    return f"strip:{name}"


def send_uid(name, to):
    return f"send:{name}>{to}"


def key_uid(fx):
    return f"key:{fx.uid}"


def branch_uid(section, i):
    return f"{section.uid}:{i}"


# ---------------------------------------------------------------------------
# Effects: numbers now, curves later
# ---------------------------------------------------------------------------

def _initial(setting, score):
    """The value of *setting* before anything moves it: its plain number, or
    what its EARLIEST curve begins with, in whatever order they were given."""
    if setting.rest is None and len(setting.curves) > 1:
        def start(o):
            if isinstance(o.first, str):
                # An unknown name is refused, with its context, by _span.
                return (score._items[o.first].start
                        if o.first in score._items else math.inf)
            return score.start if o.first is None else float(o.first)
        setting.curves.sort(key=start)
    return setting.initial


def _fx_curves(fx):
    """``{setting: Knob}`` for the settings of *fx* given as curves."""
    return {k: knob(v, f"{k!r} of effect {fx.name!r}", kind=setting_kind(k))
            for k, v in getattr(fx, 'args', {}).items() if is_moving(v)}


def _fx_meta(fx, track, score):
    args = fx.args
    for k, moving in _fx_curves(fx).items():
        args[k] = _initial(moving, score)
    entry = {"uid": fx.uid, "defName": fx.defName, "args": args}
    controls = load_ss_manifest().get(fx.defName)
    listens = controls is None or 'keyBus' in controls
    if getattr(fx, 'key', None) is not None:
        if not listens:
            able = sorted(n for n, c in load_ss_manifest().items()
                          if 'keyBus' in c)
            raise ValueError(
                f"{fx.name!r} on track {track!r} was given key={fx.key!r}, but "
                f"it does not listen to a second track. Effects that do: "
                f"{', '.join(able)}.")
        entry["key"] = fx.key
    elif (controls and controls.get('keyBus', _KEYED_BY_DEFAULT) >= 0
          and 'keyBus' not in args):
        raise ValueError(
            f"{fx.name!r} on track {track!r} needs a track to listen to: "
            f"SynthDefFX({fx.name!r}, key='kick')")
    return entry


def chain_meta(chain, track, score):
    """One insert chain as the scheduler's list of specs."""
    out = []
    for item in chain:
        if not isinstance(item, Parallel):
            out.append(_fx_meta(item, track, score))
            continue
        spec = {"parallel": item.uid}
        if item.mix is not None:
            spec["mix"] = _initial(item.mix, score)
            spec["branches"] = [{"chain": chain_meta(ch, track, score)}
                                for _, ch in item.branches]
        else:
            spec["branches"] = [
                {"uid": branch_uid(item, i), "gain": _initial(level, score),
                 "chain": chain_meta(ch, track, score)}
                for i, (level, ch) in enumerate(item.branches)]
        out.append(spec)
    return out


# ---------------------------------------------------------------------------
# The desk
# ---------------------------------------------------------------------------

def _settings(tracks, name):
    return tracks.get(name, {}).get("mixer") or {}


def mixer_meta(score, solo=None):
    """``meta['mixer']`` for *score*, or ``None`` when no channel uses it.

    Raises ``ValueError`` for a name that does not exist, a loop, or a
    routing a speaker array cannot carry.
    """
    tracks = score._tracks
    if solo is not None:
        solo = [solo] if isinstance(solo, str) else list(solo)
    if not solo and not any(
            needs_strip(_settings(tracks, n))
            or any(getattr(fx, 'key', None) for fx in
                   iter_effects(rec["inserts"]))
            for n, rec in tracks.items()):
        return None

    desk = Desk(tracks)
    _refuse_arrays(tracks, desk)
    _warn_dry_returns(score, desk)
    direct, live_sends, _ = (desk.solo(solo) if solo
                             else (set(desk.names), None, ()))

    strips, sends = {}, {}
    for name in [*desk.names, "main"]:
        st = _settings(tracks, name)
        on = name == "main" or name in direct
        if not needs_strip(st) and on:
            continue
        value = {k: (_initial(st[k], score) if k in st else neutral)
                 for k, neutral in NEUTRAL.items()}
        strips[name] = {
            "uid": strip_uid(name),
            "out": None if name == "main" else desk.out[name],
            "gain": value["gain"], "pan": value["pan"],
            "width": value["width"], "mute": value["mute"],
            "law": 1 if st.get("pan_law") == "power" else 0,
            "direct": 1 if on else 0,
        }
        taps = [
            {"uid": send_uid(name, to), "to": to, "gain": _initial(level, score),
             "mute": value["mute"], "pre": pre}
            for to, (level, pre) in (st.get("sends") or {}).items()
            if live_sends is None or (name, to) in live_sends]
        if taps:
            sends[name] = taps
    keys = []
    for source, _, fx in desk.keys:
        mute = _settings(tracks, source).get("mute")
        keys.append({"uid": key_uid(fx), "from": source, "fx": fx.uid,
                     "mute": _initial(mute, score) if mute else 0.0})
    return {"order": desk.order, "strips": strips, "sends": sends,
            "keys": keys}


def hush_for_solo(score, events, solo):
    """Turn notes that would sound beside the soloed tracks into rests.

    Solo switches channel outputs. That cannot silence notes played on a
    channel the soloed sound itself passes through: a group, or main. Rests
    keep the length of the piece, and so of a loop.
    """
    if not solo:
        return events
    names = [solo] if isinstance(solo, str) else list(solo)
    _, _, hushed = Desk(score._tracks).solo(names)
    gone, out = set(), []
    for e in events:
        if (e["type"] == "new" and e.get("defName") != "__rest__"
                and _group_of(e, score._tracks) in hushed):
            gone.add(e["id"])
            out.append({"type": "new", "id": e["id"], "defName": "__rest__",
                        "start": e["start"], "dur": e.get("dur"),
                        "pfields": {}, "group": e.get("group", "default")})
        elif e["type"] == "new" or e["id"] not in gone:
            out.append(e)
    return out


def _refuse_arrays(tracks, desk):
    """Sends into, and strips on, a chain that is not stereo."""
    wide = {n for n, rec in tracks.items() if rec.get("labels") is not None}
    if not wide:
        return
    if needs_strip(_settings(tracks, "main")):
        raise ValueError(
            "track 'main' has a level, pan, width or mute, and the score has "
            f"a speaker array on {', '.join(map(repr, sorted(wide)))}. Those "
            "work on a stereo main only so far; set them on the stereo "
            "tracks instead.")
    for name in desk.names:
        for to in [desk.out[name], *desk.sends[name]]:
            if to in wide and to != "main":
                raise ValueError(
                    f"track {name!r} feeds {to!r}, which declares speakers. "
                    f"Klotho would have to guess which speakers a stereo "
                    f"signal belongs to; play the notes on {to!r} itself.")
    for source, listener, fx in desk.keys:
        if source in wide or listener in wide:
            raise ValueError(
                f"{fx.name!r} on track {listener!r} listens to {source!r}; "
                f"side inputs work between stereo tracks only so far.")


_TOLD = set()

# Delays whose fully wet side is "input plus repeats".
_ALWAYS_DRY = frozenset({'kl_delay', 'fd_combDelay'})


def _warn_dry_returns(score, desk):
    """Say it once when a return lets the untouched sound through."""
    receiving = {to for s in desk.sends.values() for to in s}
    playing = {item.track for item in score.items()}
    manifest = load_ss_manifest()
    for name in receiving - playing - {"main"}:
        for fx in iter_effects(score._tracks[name]["inserts"]):
            controls = manifest.get(getattr(fx, 'defName', None)) or {}
            mix = fx.pfields.get('mix', controls.get('mix'))
            if getattr(fx, 'key', None) or is_moving(mix) or mix is None:
                continue
            if fx.name in _ALWAYS_DRY and (name, fx.name) not in _TOLD:
                _TOLD.add((name, fx.name))
                print(f"Klotho FYI: {fx.name!r} on {name!r} always lets the "
                      f"untouched sound through, also at mix=1, so the tracks "
                      f"that send there get louder. 'chip_echo' with mix=1 "
                      f"gives the repeats alone.")
            elif mix < 1 and (name, fx.name) not in _TOLD:
                _TOLD.add((name, fx.name))
                print(f"Klotho FYI: {fx.name!r} on {name!r} has mix={mix:g}, so "
                      f"part of what is sent there comes back untouched and "
                      f"makes the tracks that send to it louder. On a shared "
                      f"effect mix=1 is usual.")


def needed_defs(meta, control_data=None):
    """Infrastructure SynthDefs a payload's desk instantiates."""
    names = set()
    if (meta or {}).get("mixer"):
        names |= {"__klStrip", "__klSend"}

    def walk(chain):
        for spec in chain or ():
            if not isinstance(spec, dict):
                continue
            if "parallel" in spec:
                names.add("__klMix" if "mix" in spec else "__klSend")
                for b in spec["branches"]:
                    walk(b["chain"])
            elif spec.get("defName"):
                names.add(spec["defName"])
    for chain in ((meta or {}).get("inserts") or {}).values():
        walk(chain)
    for d in (control_data or {}).get("descriptors") or ():
        names.add("__klEnvSmooth" if d.get("smooth") else "__klEnvCtrl")
    return names


def lost_in_other_players(meta, descriptors):
    """What a player that reads ``Score.write`` files but not the desk gets
    wrong, as sentences; empty when it plays the whole score.

    The file holds everything. The SuperCollider player (Klotho-SC) reads
    tracks, plain insert chains and control envelopes, and passes over the
    rest without a word.
    """
    meta = meta or {}
    lost = []

    def names(found):
        return ', '.join(repr(n) for n in found)

    mixer = meta.get("mixer") or {}
    if mixer.get("strips"):
        lost.append(f"the levels, places, mutes, sends and groups set on "
                    f"{names(mixer['strips'])} are left out")
    if mixer.get("keys"):
        listening = {k["fx"] for k in mixer["keys"]}
        lost.append("the effects that listen to another track do not hear it, "
                    "on " + names(
                        n for n, chain in (meta.get("inserts") or {}).items()
                        if listening & set(_chain_uids(chain))))
    beside = [n for n, chain in (meta.get("inserts") or {}).items()
              if any("parallel" in spec for spec in chain)]
    if beside:
        lost.append(f"tracks with Parallel effects are silent: "
                    f"{names(beside)}")
    if any(d.get("smooth") for d in descriptors or ()):
        lost.append("curves on tracks and effects stand still")
    if len({d["numFrames"] for d in descriptors or () if "numFrames" in d}) > 1:
        # It takes all tables for equally long, so it reads across them.
        lost.append("curves of different table lengths are read from the "
                    "wrong place, or the file is refused")
    return lost


def _chain_uids(chain):
    for spec in chain:
        if "parallel" in spec:
            for branch in spec["branches"]:
                yield from _chain_uids(branch["chain"])
        else:
            yield spec.get("uid")


# ---------------------------------------------------------------------------
# Curves
# ---------------------------------------------------------------------------

def _span(over, score, shift, what):
    """``(start, end)`` in payload seconds of an :class:`Over`."""
    items = score._items

    def edge(where, end):
        if isinstance(where, str):
            if where not in items:
                raise ValueError(
                    f"{what} follows a curve over {over.where()}, and the "
                    f"score has no item named {where!r}. Items: "
                    f"{', '.join(items) or '(none)'}.")
            item = items[where]
            return item.end if end else item.start
        return float(where) + shift

    if over.first is None:
        return score.start, score.end
    t0, t1 = edge(over.first, False), edge(over.last, True)
    if not t1 > t0:
        raise ValueError(f"{what} follows a curve over {over.where()}, which "
                         f"ends before it begins")
    if t0 < 0:
        raise ValueError(f"{what} follows a curve that begins before the "
                         f"score does ({over.where()})")
    return t0, t1


def _samples(over, dur, setting, what):
    curve = over.curve
    if not isinstance(curve, Envelope) and not callable(curve):
        return np.full(2, setting.clip(float(curve)), dtype=np.float32)
    n = min(_MAX_FRAMES, max(_MIN_FRAMES, math.ceil(dur / _FRAME_SECONDS) + 1))
    if isinstance(curve, Envelope):
        values = np.asarray(
            curve.sample(np.linspace(0.0, curve.total_time, n)), dtype=float)
    else:
        values = np.array([curve_number(curve(float(t)), what, setting.kind)
                           for t in np.linspace(0.0, dur, n)])
    if setting.lo is not None or setting.hi is not None:
        values = np.clip(values, setting.lo, setting.hi)
    return values.astype(np.float32)


def _group_of(event, tracks):
    g = event.get("group") or "default"
    return g if g in tracks else "main"


def point_out_idle_tracks(score, events):
    """Warn about tracks with no notes that nothing else uses either."""
    playing = {item.track or "main" for item in score.items()}
    playing |= {_group_of(e, score._tracks) for e in events}
    warn_idle_tracks(score._tracks, playing)


def _desk_targets(score):
    """``(what, setting, param, [node uid], rest)`` for every moving value
    that belongs to a node which lives as long as the piece."""
    tracks = score._tracks
    keys_of = {}
    for rec in tracks.values():
        for fx in iter_effects(rec["inserts"]):
            if getattr(fx, 'key', None):
                keys_of.setdefault(fx.key, []).append(key_uid(fx))
    for name, rec in tracks.items():
        st = rec.get("mixer") or {}
        for k in NEUTRAL:
            if k in st and st[k].curves:
                uids = [strip_uid(name)]
                if k == "mute":
                    # Later taps hear a channel the strip has muted already.
                    uids += [send_uid(name, to)
                             for to, (_, pre) in (st.get("sends") or {}).items()
                             if pre]
                    uids += keys_of.get(name, [])
                yield f"{k} of track {name!r}", st[k], k, uids
        for to, (level, _) in (st.get("sends") or {}).items():
            if level.curves:
                yield (f"the send from {name!r} to {to!r}", level, "gain",
                       [send_uid(name, to)])
        for fx in iter_effects(rec["inserts"]):
            controls = load_ss_manifest().get(getattr(fx, 'defName', None))
            for k, setting in _fx_curves(fx).items():
                what = f"{k!r} of effect {fx.name!r} on track {name!r}"
                if controls is not None and k not in controls:
                    raise ValueError(
                        f"{what} follows a curve, and the effect has no such "
                        f"setting. It has: "
                        f"{', '.join(c for c in controls if not c.endswith('Bus'))}.")
                yield what, setting, k, [fx.uid]
        for sec in iter_sections(rec["inserts"]):
            if sec.mix is not None and sec.mix.curves:
                yield f"a Parallel mix on track {name!r}", sec.mix, "mix", [sec.uid]
            for i, (level, _) in enumerate(sec.branches):
                if level is not None and level.curves:
                    yield (f"the level of Parallel branch {i} on track "
                           f"{name!r}", level, "gain", [branch_uid(sec, i)])


def mixer_curves(score, events, descriptors, shift=0.0):
    """Append every curve of the desk to *events* and *descriptors*.

    Call after all items are lowered and while the score is still on the
    payload's timeline; *shift* is what was added to its times to get there.
    """
    if not any((rec.get("mixer") or rec["inserts"])
               for rec in score._tracks.values()):
        return
    taken = {}
    for d in descriptors:
        for t in d["targets"]:
            for p in d["pfields"]:
                taken.setdefault((t["id"], p), []).append(
                    (d["start"], d["start"] + d["duration"],
                     "an envelope applied inside a unit"))

    def claim(what, param, uids, t0, t1, label):
        for uid in uids:
            spans = taken.setdefault((uid, param), [])
            for a, b, other in spans:
                if a < t1 - 1e-9 and t0 < b - 1e-9:
                    raise ValueError(
                        f"{what} is moved by two curves at once: {label} and "
                        f"{other} overlap. Give each its own stretch.")
            spans.append((t0, t1, label))

    def add(over, setting, param, targets, t0, t1, smooth, what):
        descriptors.append({
            "samples": _samples(over, t1 - t0, setting, what),
            "pfields": [param], "start": t0, "duration": t1 - t0,
            "targets": targets, "smooth": smooth,
        })

    for what, setting, param, uids in list(_desk_targets(score)):
        spans = [(*_span(o, score, shift, what), o) for o in setting.curves]
        if not score._items:
            continue
        for t0, t1, o in spans:
            claim(what, param, uids, t0, t1, f"the curve over {o.where()}")
        if min(s[0] for s in spans) > 1e-9:
            # Put the resting value back at the start of every loop cycle.
            # In front of all events, so that a unit that plays the same
            # effect from 0 on has the last word.
            events[:0] = [{"type": "set", "id": uid, "start": 0.0,
                           "pfields": {param: _initial(setting, score)},
                           "group": "main", "_rest": True} for uid in uids]
        for t0, t1, o in spans:
            _drop_sets(events, set(uids), param, t0, t1)
            add(o, setting, param,
                [{"id": uid, "startTime": t0} for uid in uids],
                t0, t1, True, what)

    # When each synth is let go. A slur is one synth: a `new` for its first
    # note and a `set` with a length of its own for every later one.
    ends = {}
    for e in events:
        if e["type"] == "release":
            continue
        dur = e.get("dur")
        if dur is None:
            dur = math.inf if e["type"] == "new" else 0.0
        ends[e["id"]] = max(ends.get(e["id"], 0.0), e["start"] + dur)

    for name, rec in score._tracks.items():
        for param, setting in ((rec.get("mixer") or {}).get("notes") or {}).items():
            what = f"{param!r} of the notes of track {name!r}"
            for o in setting.curves:
                t0, t1 = _span(o, score, shift, what)
                hit = [e for e in events
                       if e.get("type") == "new"
                       and e.get("defName") != "__rest__"
                       and _group_of(e, score._tracks) == name
                       and e["start"] < t1 - 1e-9
                       and ends[e["id"]] > t0 + 1e-9]
                if not hit:
                    print(f"Klotho FYI: {what} follow a curve over "
                          f"{o.where()}, and no note of that track is held "
                          f"there.")
                    continue
                _refuse_missing_setting(hit, param, what)
                ids = [e["id"] for e in hit]
                claim(what, param, ids, t0, t1, f"the curve over {o.where()}")
                _drop_sets(events, set(ids), param, t0, t1)
                add(o, setting, param,
                    [{"id": e["id"], "startTime": max(e["start"], t0)}
                     for e in hit],
                    t0, t1, False, what)


def _drop_sets(events, ids, param, t0, t1):
    """Remove *param* from ``set`` events inside the stretch: a set value
    would unhook the node from the curve."""
    for e in events:
        if (e.get("type") == "set" and e["id"] in ids
                and param in e["pfields"]
                and t0 - 1e-9 <= e["start"] < t1 - 1e-9):
            e["pfields"] = {k: v for k, v in e["pfields"].items() if k != param}


def _refuse_missing_setting(hit, param, what):
    manifest = load_ss_manifest()
    defs = {e["defName"] for e in hit}
    missing = sorted(d for d in defs
                     if d in manifest and param not in manifest[d])
    if missing:
        have = sorted(d for d in defs - set(missing) if d in manifest)
        raise ValueError(
            f"{what} follow a curve, and {', '.join(map(repr, missing))} "
            f"{'has' if len(missing) == 1 else 'have'} no {param!r}"
            + (f" (it is there in {', '.join(map(repr, have))})" if have else "")
            + ". A curve can cross from one instrument to another only when "
              "all of them have the setting.")
