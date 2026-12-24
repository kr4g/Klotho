"""What a :class:`~klotho.thetos.composition.score.Score` channel can say.

Every track of a score is a mixer **channel**::

    notes, other channels, sends -> effects -> gain -> width -> pan -> out
                                            |                    |
                                       send, pre            send (normal)

A group is a channel other channels name as their ``out``.  A return is a
channel other channels name in their ``sends``.  Nothing has to be declared
as one or the other, and the order of declaring does not matter.

This module holds the vocabulary used inside ``Score.track(...)``:

* :class:`Parallel`, :data:`dry` -- effects side by side;
* :func:`pre` -- a send taken before the fader;
* :func:`over` -- a curve laid over named items of the score;

and the checks that need the whole desk at once (names, loops, order,
solo).  It knows nothing about any audio engine; turning a desk into engine
messages is ``klotho.utils.playback.supersonic.mixer_lowering``.
"""

from __future__ import annotations

import copy
import math
import warnings
from difflib import get_close_matches
from uuid import uuid4

import numpy as np

from klotho.dynatos.envelopes import Envelope
from klotho.thetos.instruments._shared import (
    load_ss_manifest, setting_kind, without_unit,
)
from klotho.thetos.instruments.base import Effect

__all__ = ['Parallel', 'dry', 'pre', 'over']


# ---------------------------------------------------------------------------
# Values: a number, a curve, or several curves one after another
# ---------------------------------------------------------------------------

class Over:
    """A curve and the stretch of the score it is laid over.

    Made by :func:`over`.
    """

    __slots__ = ('curve', 'first', 'last')

    def __init__(self, curve, first=None, last=None):
        self.curve = curve
        self.first = first
        self.last = last

    def where(self):
        """The stretch in words, for messages."""
        if self.first is None:
            return 'the whole score'
        if self.first == self.last:
            return repr(self.first)
        return f"{self.first!r} to {self.last!r}"

    def __repr__(self):
        args = [repr(self.curve)]
        if self.first is not None:
            args.append(repr(self.first))
            if self.last != self.first:
                args.append(repr(self.last))
        return f"over({', '.join(args)})"


def over(curve, first=None, last=None):
    """Lay a curve over a stretch of the score.

    Use the result anywhere a mixer value is expected.

    Parameters
    ----------
    curve : Envelope, function or number
        An :class:`~klotho.dynatos.envelopes.Envelope` is stretched to fit.
        A function is called with the seconds since the start of the stretch.
        A number holds.
    first, last : str or float, optional
        Names of score items: the stretch runs from the start of *first* to
        the end of *last* (or of *first*, when *last* is left out), pauses
        included.  The names are looked up when the score is played, so the
        curve follows an item that is moved or lengthened.  Numbers are
        absolute score seconds.  With neither, the whole score.

    Examples
    --------
    >>> score.track('lead', pan=over(Envelope([-1, 1, 0]), 'verse', 'chorus'))
    >>> score.track('pad', gain=over(lambda t: 0.8 + 0.2 * sin(t), 'bridge'))
    """
    if isinstance(curve, Over):
        raise TypeError("over() is already laid over a stretch; name both "
                        "ends in one call: over(curve, 'verse', 'chorus')")
    if isinstance(curve, bool):
        curve = float(curve)
    if not (isinstance(curve, Envelope) or callable(curve) or _is_number(curve)):
        raise TypeError(f"over() needs an Envelope, a function of seconds or "
                        f"a number, got {curve!r}")
    if first is None and last is not None:
        raise ValueError("over() was given an end but no start")
    if last is None:
        if _is_number(first):
            raise ValueError(f"over(curve, {first}) starts at a time in "
                             f"seconds, so it needs an end too: "
                             f"over(curve, {first}, {first + 4})")
        last = first
    for end in (first, last):
        if not (end is None or isinstance(end, str) or _is_number(end)):
            raise TypeError(f"over() takes item names or seconds, got {end!r}")
    return Over(curve, first, last)


def _is_number(x):
    if isinstance(x, bool) or isinstance(x, (str, bytes)):
        return False
    try:
        return math.isfinite(float(x)) and not callable(x)
    except (TypeError, ValueError):
        return False


def is_moving(value):
    """True for a value that is a curve, not a plain number."""
    if isinstance(value, (Envelope, Over)) or callable(value):
        return True
    return (isinstance(value, (list, tuple))
            and any(isinstance(v, (Envelope, Over)) or callable(v)
                    for v in value))


class Knob:
    """One checked mixer setting: a resting value and the curves on it."""

    __slots__ = ('rest', 'curves', 'lo', 'hi', 'kind')

    def __init__(self, rest, curves, lo, hi, kind=None):
        self.kind = kind
        self.rest = rest
        self.curves = curves
        self.lo = lo
        self.hi = hi

    @property
    def initial(self):
        """Value before the first curve.

        The plain number when one was given; otherwise the value the first
        curve starts with, so that a fade-in is silent before it begins and
        a fade-out is not.
        """
        if self.rest is not None:
            return self.rest
        c = self.curves[0].curve
        if isinstance(c, Envelope):
            v = float(c.values[0])
        elif callable(c):
            v = curve_number(c(0.0), 'the function', self.kind)
        else:
            v = float(c)
        return self.clip(v)

    def clip(self, v):
        if self.lo is not None:
            v = max(self.lo, v)
        if self.hi is not None:
            v = min(self.hi, v)
        return v


def curve_number(v, what, kind=None):
    v = without_unit(v, kind, what)
    if isinstance(v, (bool, np.bool_)):     # mute=lambda t: t > 2
        return float(v)
    if not _is_number(v):
        raise ValueError(f"{what} must give a finite number, got {v!r}")
    return float(v)


def _curve_without_units(curve, kind, what):
    """*curve* with typed units among its values turned into numbers.

    A copy when there are any: the envelope belongs to the composer. Its
    shape between two points stays its own, so decibels are converted at the
    points and a straight line is straight in level.
    """
    if not isinstance(curve, Envelope):
        return without_unit(curve, kind, what)
    given = curve.values
    values = [without_unit(v, kind, what) for v in given]
    if all(a is b for a, b in zip(given, values)):
        return curve
    curve = copy.copy(curve)
    curve._values = values
    curve._at_time_cache = {}
    return curve


def knob(value, what, lo=None, hi=None, rest_allowed=True, kind=None):
    """Check one mixer value and return it as a :class:`Knob`.

    *kind* says which typed units it understands (see
    :func:`~klotho.thetos.instruments._shared.setting_kind`).

    A plain number outside ``lo..hi`` is refused; a curve is held at the
    limit while it plays, because a curve that grazes its limit is ordinary.
    """
    value = without_unit(value, kind, what)
    if isinstance(value, bool):
        value = float(value)
    if _is_number(value):
        v = float(value)
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            limits = (f"at least {lo:g}" if hi is None
                      else f"between {lo:g} and {hi:g}")
            raise ValueError(f"{what} must be {limits}, got {value}")
        if not rest_allowed:
            raise ValueError(
                f"{what} is a plain number, and a plain number belongs on the "
                f"notes themselves; give a curve here")
        return Knob(v, [], lo, hi, kind)
    parts = list(value) if isinstance(value, (list, tuple)) else [value]
    rest, curves = None, []
    for i, part in enumerate(parts):
        if isinstance(part, bool):
            part = float(part)
        if i == 0 and len(parts) > 1 and _is_number(part):
            rest = knob(part, what, lo, hi, rest_allowed, kind).rest
        elif isinstance(part, Over):
            curves.append(Over(_curve_without_units(part.curve, kind, what),
                               part.first, part.last))
        elif isinstance(part, Envelope) or callable(part):
            curves.append(Over(_curve_without_units(part, kind, what)))
        else:
            raise TypeError(
                f"{what} must be a number, an Envelope, a function of "
                f"seconds, over(...), or a list of those one after another; "
                f"got {part!r}")
    if not curves:
        raise TypeError(f"{what} is an empty list")
    return Knob(rest, curves, lo, hi, kind)


# ---------------------------------------------------------------------------
# Sends
# ---------------------------------------------------------------------------

class Pre:
    """A send level taken before the fader.  Made by :func:`pre`."""

    __slots__ = ('level',)

    def __init__(self, level):
        self.level = level

    def __repr__(self):
        return f"pre({self.level!r})"


def pre(level):
    """A send taken before gain, width and pan.

    >>> score.track('lead', gain=0, sends={'hall': pre(1)})   # reverb only
    """
    return Pre(level)


# ---------------------------------------------------------------------------
# Parallel effects
# ---------------------------------------------------------------------------

class _Dry:
    __slots__ = ()

    def __repr__(self):
        return 'dry'


dry = _Dry()
"""The untouched sound, as a branch of :class:`Parallel`."""


class Parallel:
    """Effects side by side: the sound is copied, treated, and added up.

    Goes anywhere an effect goes in ``Score.track(inserts=...)``, also
    inside another ``Parallel``.

    Parameters
    ----------
    branches : list
        Each branch is :data:`dry`, an effect, or a list of effects applied
        in order; or a pair ``(level, branch)``.  A branch without a level
        is at 1.  Levels are simply added up: two equal branches are 6 dB
        louder than one.
    mix : number or curve, optional
        For the untouched sound against **one** chain: 0 is only the
        untouched sound, 1 only the chain, with an equal-power crossfade
        between.  *branches* is then that chain.

    Examples
    --------
    >>> Parallel([dry, (0.4, crush)])              # crush slipped underneath
    >>> Parallel([dry, (0.4, [drive, crush])])     # two effects in order
    >>> Parallel([drive, crush], mix=0.3)          # crossfade to a chain
    """

    def __init__(self, branches, *more, mix=None):
        self._uid = uuid4().hex[:12]
        if len(more) == 1 and mix is None and not _holds_sound(more[0]):
            mix = more[0]
        elif more:
            raise TypeError("Parallel takes its branches in one list, in "
                            "square brackets: Parallel([dry, (0.4, effect)])")
        if mix is not None:
            self.mix = knob(mix, 'Parallel mix', 0, 1)
            if any(isinstance(x, tuple) for x in _as_list(branches)):
                raise ValueError("a branch with a level and mix= say the same "
                                 "thing twice; use one of them")
            chain = _chain(branches)
            if chain and any(x is dry for x in _as_list(branches)[1:]):
                raise ValueError("with mix=, give Parallel one chain of "
                                 "effects; the untouched sound is the other "
                                 "side of the mix")
            if not chain:
                raise ValueError("Parallel(mix=...) needs at least one effect")
            self.branches = [(None, []), (None, chain)]
            return
        self.mix = None
        if not isinstance(branches, (list, tuple)) or not branches:
            raise TypeError(f"Parallel takes a list of branches, such as "
                            f"Parallel([dry, effect]); got {branches!r}")
        if isinstance(branches, tuple):
            raise TypeError("Parallel takes a list of branches in square "
                            "brackets: Parallel([dry, (0.4, effect)])")
        self.branches = []
        for i, b in enumerate(branches):
            level = 1.0
            if isinstance(b, tuple):
                if len(b) != 2:
                    raise TypeError(f"branch {i} must be (level, effects), "
                                    f"got {b!r}")
                level, b = b
            self.branches.append(
                (knob(level, f"the level of Parallel branch {i}", 0,
                      kind='level'),
                 _chain(b)))

    @property
    def uid(self):
        """str : Unique identifier of this section."""
        return self._uid

    def effects(self):
        """All effects inside, in signal order, nested ones included."""
        for _, chain in self.branches:
            yield from iter_effects(chain)

    def with_fresh_uids(self, copy_chain):
        """A copy for another chain; *copy_chain* copies a list of effects."""
        new = object.__new__(Parallel)
        new._uid = uuid4().hex[:12]
        new.mix = self.mix
        new.branches = [(lv, copy_chain(ch)) for lv, ch in self.branches]
        return new

    def __repr__(self):
        if self.mix is not None:
            return f"Parallel({self.branches[1][1]!r}, mix=...)"
        return f"Parallel({[ch or dry for _, ch in self.branches]!r})"


def _holds_sound(x):
    """True for a branch, or anything with one inside."""
    if isinstance(x, (list, tuple)):
        return any(map(_holds_sound, x))
    return x is dry or isinstance(x, (Effect, Parallel))


def _as_list(x):
    return list(x) if isinstance(x, (list, tuple)) else [x]


def _chain(items):
    """A branch's content as a flat list of effects and sections."""
    out = []
    for x in _as_list(items):
        if x is dry:
            continue
        if isinstance(x, tuple):
            raise TypeError(
                f"{x!r} gives a level to one effect of a chain. A level "
                f"belongs to a whole branch: (0.4, [effect, effect]). For a "
                f"partly treated sound use the effect's own mix")
        if not isinstance(x, (Effect, Parallel)):
            raise TypeError(f"expected an effect, a list of effects, dry or "
                            f"Parallel(...), got {x!r}")
        out.append(x)
    return out


def iter_effects(chain):
    """Every :class:`Effect` in a chain, looking inside parallel sections."""
    for x in chain:
        if isinstance(x, Parallel):
            yield from x.effects()
        else:
            yield x


def iter_sections(chain):
    """Every :class:`Parallel` in a chain, nested ones included."""
    for x in chain:
        if isinstance(x, Parallel):
            yield x
            for _, sub in x.branches:
                yield from iter_sections(sub)


# ---------------------------------------------------------------------------
# One channel's settings
# ---------------------------------------------------------------------------

PAN_LAWS = ('balance', 'power')

_LIMITS = {'gain': (0, None), 'pan': (-1, 1), 'width': (0, 2), 'mute': (0, 1)}
NEUTRAL = {'gain': 1.0, 'pan': 0.0, 'width': 1.0, 'mute': 0.0}


def needs_strip(settings):
    """True when a channel's settings are more than passing sound to main."""
    if settings.get("out", "main") != "main" or settings.get("sends"):
        return True
    return any(
        k in settings and (settings[k].curves or settings[k].rest != neutral)
        for k, neutral in NEUTRAL.items())


def channel_settings(name, stated):
    """Check the mixer arguments of one ``Score.track`` call.

    *stated* maps argument name to value, unstated ones left out.  Returns a
    dict of checked settings with the same keys.
    """
    out = {}
    for key, value in stated.items():
        what = f"{key} of track {name!r}"
        if key in _LIMITS:
            out[key] = knob(value, what, *_LIMITS[key],
                            kind='level' if key == 'gain' else None)
        elif key == 'pan_law':
            if value not in PAN_LAWS:
                raise ValueError(f"pan_law of track {name!r} must be "
                                 f"'balance' or 'power', got {value!r}")
            out[key] = value
        elif key == 'out':
            if not isinstance(value, str):
                raise TypeError(f"out of track {name!r} must be the name of a "
                                f"track, got {value!r}")
            if name == 'main':
                raise ValueError("'main' is the end of the desk; it has no out")
            out[key] = value
        elif key == 'sends':
            out[key] = _sends(name, value)
        elif key == 'notes':
            if not isinstance(value, dict):
                raise TypeError(
                    f"notes= of track {name!r} takes a dict from a setting of "
                    f"the instrument to a curve, such as "
                    f"notes={{'cutoff': Envelope([200, 2000])}}")
            out[key] = {
                p: knob(v, f"{p!r} for the notes of track {name!r}",
                        rest_allowed=False, kind=setting_kind(p))
                for p, v in value.items()}
    return out


def _sends(name, value):
    if not isinstance(value, dict):
        raise TypeError(f"sends of track {name!r} must be a dict from track "
                        f"name to level, such as {{'hall': 0.3}}; got {value!r}")
    if name == 'main' and value:
        raise ValueError("'main' is the end of the desk; it cannot send "
                         "anywhere")
    out = {}
    for to, level in value.items():
        if not isinstance(to, str):
            raise TypeError(f"track {name!r} sends to {to!r}; name the track "
                            f"it sends to")
        is_pre = isinstance(level, Pre)
        out[to] = (knob(level.level if is_pre else level,
                        f"the send from {name!r} to {to!r}", 0,
                        kind='level'), is_pre)
    return out


# ---------------------------------------------------------------------------
# Likely slips, pointed out and never refused
# ---------------------------------------------------------------------------

def _warn(message):
    from klotho.thetos.composition.compositional import (
        _klotho_caller_stacklevel,
    )
    warnings.warn(message, UserWarning,
                  stacklevel=_klotho_caller_stacklevel())


def _did_you_mean(name, known, cutoff=0.6):
    # A track may be called 3.
    close = isinstance(name, str) and get_close_matches(
        name, [k for k in known if isinstance(k, str)], 1, cutoff)
    return f" Did you mean {close[0]!r}?" if close else ""


def warn_misspelt_effects(chain, track):
    """Point out effects and settings of a chain the engine does not have.

    A warning, because the engine ignores such a setting and a score that
    holds one plays; and an unknown effect may still be registered later.
    """
    manifest = load_ss_manifest()
    for fx in iter_effects(chain):
        name = getattr(fx, 'defName', None)
        # SuperSonic fetches the effects that come with it by name.
        if not isinstance(name, str) or name.startswith('sonic-pi-'):
            continue
        controls = manifest.get(name)
        if controls is None:
            effects = [n for n, c in manifest.items()
                       if 'inBus' in c and not n.startswith('__')]
            _warn(f"Klotho has no effect named {name!r}, and track {track!r} "
                  f"is silent in the browser without it."
                  f"{_did_you_mean(name, effects)} (An effect of your own "
                  f"has to be registered before you play.)")
            continue
        able = [c for c in controls if not c.endswith('Bus')]
        for k in fx.pfields:
            # A curve on a setting that is not there is refused when played.
            if k in controls or is_moving(fx.pfields[k]):
                continue
            hint = _did_you_mean(k, able, 0.5)
            _warn(f"effect {name!r} on track {track!r} has no setting {k!r}, "
                  f"so it is ignored.{hint}"
                  + ("" if hint else f" It has: {', '.join(able)}."))


def warn_idle_tracks(tracks, playing):
    """Point out declared tracks that nothing reaches.

    *playing* are the tracks with music on them. A track others go out to,
    send to or listen to is in use, whatever feeds those.
    """
    used = {'main', *playing}
    for rec in tracks.values():
        mixer = rec.get('mixer') or {}
        used.add(mixer.get('out', 'main'))
        used.update(mixer.get('sends') or ())
        used.update(getattr(fx, 'key', None)
                    for fx in iter_effects(rec['inserts']))
    idle = [n for n in tracks if n not in used]
    if not playing or not idle:
        return
    busy = [n for n in tracks if n in used and n != 'main']
    _warn(' '.join(
        f"track {n!r} has no notes and nothing goes into it, so it is "
        f"silent.{_did_you_mean(n, busy)}" for n in idle))


# ---------------------------------------------------------------------------
# The whole desk: names, loops, order, solo
# ---------------------------------------------------------------------------

class Desk:
    """Who feeds whom in a score, checked.

    Raises ``ValueError`` for a name that does not exist and for a loop.
    """

    def __init__(self, tracks):
        self.tracks = tracks
        self.names = [n for n in tracks if n != 'main']
        self.out = {}
        self.sends = {}
        self.keys = []          # (source, listener, effect)
        for name in self.names:
            self.out[name] = self.setting(name, 'out') or 'main'
            self.sends[name] = dict(self.setting(name, 'sends') or {})
            self._need(self.out[name], f"track {name!r} goes to")
            for to in self.sends[name]:
                self._need(to, f"track {name!r} sends to")
        for name, rec in tracks.items():
            for fx in iter_effects(rec['inserts']):
                source = getattr(fx, 'key', None)
                if source is not None:
                    self._need(source, f"{fx.name!r} on track {name!r} "
                                       f"listens to")
                    self.keys.append((source, name, fx))
        self.order = self._order()

    def setting(self, name, key):
        return (self.tracks.get(name, {}).get('mixer') or {}).get(key)

    def _need(self, target, who):
        if target == 'main' or target in self.names:
            return
        hint = _did_you_mean(target, self.names)
        raise ValueError(f"{who} {target!r}, and there is no such track.{hint} "
                         f"Tracks: {', '.join(self.names)}.")

    def _feeds(self):
        """name -> channels it feeds (out, sends, side inputs)."""
        feeds = {n: [self.out[n], *self.sends[n]] for n in self.names}
        feeds['main'] = []
        for source, listener, _ in self.keys:
            feeds[source].append(listener)
        return feeds

    def _order(self):
        feeds = self._feeds()
        loop = _find_loop(feeds)
        if loop:
            raise ValueError(
                f"the desk has a loop: {' -> '.join(loop)}. A channel cannot "
                f"feed itself, not even by way of others. For repeats that "
                f"feed back, use the decayTime of a delay effect.")
        waiting = {n: 0 for n in feeds}
        for targets in feeds.values():
            for t in set(targets):
                waiting[t] += 1
        left, order = list(self.names), []
        while left:
            # The first declared channel nothing is still waiting to feed:
            # a desk without routing keeps its order of declaring.
            n = next(x for x in left if waiting[x] == 0)
            left.remove(n)
            order.append(n)
            for t in set(feeds[n]):
                waiting[t] -= 1
        return order

    def solo(self, names):
        """What stays audible when *names* are soloed.

        Returns ``(direct, sends, hushed)``: the channels whose own output
        is on, the ``(from, to)`` sends that are on, and the channels a
        soloed sound only passes through, whose own notes must not sound.
        """
        for n in names:
            self._need(n, "solo names")
        full = set(names)               # everything in these is wanted whole
        up = set(names)
        for n in self.names:            # members of a soloed group
            t, seen = n, []
            while t != 'main':
                seen.append(t)
                if t in full:
                    up.update(seen)
                    break
                t = self.out[t]
        feed = self._suppliers(up)      # what fills a soloed return
        down = set(up)
        todo = list(up)
        while todo:                     # on the way to the loudspeakers
            n = todo.pop()
            for t in ([self.out[n], *self.sends[n]] if n != 'main' else []):
                if t not in down:
                    down.add(t)
                    todo.append(t)
        if 'main' in full:
            down = set(self.names) | {'main'}
        hushed = (down | {'main'}) - feed if 'main' not in full else set()
        # Side inputs keep working: supply what an audible effect listens to.
        # A listened-to channel the soloed sound passes through is left out,
        # since anything let into it would be heard.
        heard = down | feed
        grew = True
        while grew:
            keys = {s for s, listener, _ in self.keys
                    if listener in heard | feed and s not in down | feed}
            grew = bool(keys)
            feed |= self._suppliers(keys)
        direct = {n for n in self.names
                  if n in down or self.out[n] in feed}
        sends = {(n, t) for n in self.names for t in self.sends[n]
                 if n in down or t in feed}
        return direct, sends, hushed

    def _suppliers(self, names):
        """*names* and every channel whose sound reaches them."""
        found = set(names)
        grew = True
        while grew:
            grew = False
            for n in self.names:
                if n not in found and (self.out[n] in found
                                       or found & set(self.sends[n])):
                    found.add(n)
                    grew = True
        return found


def _find_loop(feeds):
    done, path = set(), []

    def visit(n):
        if n in path:
            return path[path.index(n):] + [n]
        if n in done:
            return None
        path.append(n)
        for t in feeds[n]:
            loop = visit(t)
            if loop:
                return loop
        path.pop()
        done.add(n)
        return None

    for n in feeds:
        loop = visit(n)
        if loop:
            return loop
    return None
