"""
Envelopes for shaping the dynamics of musical sequences.

This module provides the Envelope class for creating and manipulating
time-varying amplitude or parameter envelopes with support for various
curve shapes and normalization options.
"""

import math
import numbers
import sys
from bisect import bisect_left
from fractions import Fraction

import numpy as np

from .utils.curves import _curve_progress

__all__ = [
    'Envelope',
]


def _exact(x):
    """The exact rational value of a finite real number."""
    if isinstance(x, numbers.Rational):
        return Fraction(x)
    return Fraction(float(x))


# An envelope's total duration has to be a float.
_FLOAT_MAX = Fraction(sys.float_info.max)


def _per_segment(arg):
    """``arg`` as a per-segment list, or None if it is one value for all.

    A list, a tuple or an ndarray of one or more dimensions is a sequence; a
    0-d array is a number. An ndarray used to be taken for a single value and
    copied once per segment, so it never reached the length check below and
    died on the first finiteness test with a raw TypeError that named
    neither argument -- whatever its length, including the right one (AF35-25).
    """
    if isinstance(arg, np.ndarray):
        return arg.tolist() if arg.ndim > 0 else None
    if isinstance(arg, (list, tuple)):
        return [_number(x) for x in arg]
    return None


def _number(x):
    """``x``, with a 0-d ndarray unwrapped to the Python number it holds.

    A 0-d array is one number, but a MUTABLE one. Stored as given, the
    caller's own array sat inside the envelope (as a scalar ``times`` or
    ``curve``, in every segment at once), so writing into it changed the
    envelope behind both caches -- the AUD-23 hybrid by another door.
    """
    if isinstance(x, np.ndarray) and x.ndim == 0:
        return x.item()
    return x

class Envelope:
    """
    A flexible envelope generator for time-varying parameter control.
    
    The Envelope class creates smooth transitions between a series of values
    over specified time durations, with support for curve shaping, normalization,
    and scaling. The envelope is immutable after construction: ``values``,
    ``times`` and ``curve`` hand out copies, so writing into the list one of
    them returns changes nothing, and a 0-d array passed in is stored as the
    number it holds, so writing into that array later changes nothing either.
    
    Parameters
    ----------
    values : list
        List of breakpoint values to interpolate between. At least two are
        required, since an envelope interpolates between breakpoints. Every
        value must be finite.
    times : float or sequence, optional
        Duration(s) for each segment, which must be finite and non-negative.
        If a single value, all segments use the same duration. If a sequence
        (a list, a tuple or a 1-D array), it must have one fewer element than
        values. Default is 1.0.
    curve : float or sequence, optional
        Curve shape for each segment, which must be finite. 0 = linear,
        negative = exponential, positive = logarithmic. If a single value, all
        segments use the same curve; if a sequence (a list, a tuple or a 1-D
        array), it must have one fewer element than values. Default is 0.0.
    warp : str, optional
        Interpolation domain for all segments: ``'lin'`` (default)
        interpolates values linearly; ``'exp'`` interpolates in the
        exponential (log) domain, i.e. a linexp mapping suited to
        perceptual parameters such as frequency. ``warp`` composes with
        ``curve``: the curve shapes the segment progress first, then the
        (possibly exponential) interpolation is applied. ``'exp'``
        requires every value to be strictly positive.
    normalize_values : bool, optional
        Whether to normalize values to 0-1 range at construction. Default is False.
    normalize_times : bool, optional
        Whether to normalize times to sum to 1 at construction, so that
        ``total_time`` is exactly ``time_scale``. Default is False.
    value_scale : float, optional
        Scale factor applied to all values at construction. Must be finite.
        Default is 1.0.
    time_scale : float, optional
        Scale factor applied to all times when computing durations. Must be
        finite and non-negative. Default is 1.0.

    Raises
    ------
    ValueError
        If fewer than two values are given; if a supplied ``times`` or
        ``curve`` sequence does not have exactly one entry per segment; if any
        segment time or ``time_scale`` is negative, NaN or infinite; if the
        total duration (the sum of the times, times ``time_scale``) exceeds
        the largest float; if any value (after normalization and scaling),
        ``value_scale`` or curve is NaN or infinite; if ``warp`` is neither
        ``'lin'`` nor ``'exp'``; or if ``warp='exp'`` and any value is not
        strictly positive after normalization and scaling.

    Examples
    --------
    >>> env = Envelope([0, 1, 0.5, 0], times=[0.1, 0.8, 0.1])
    >>> env.at_time(0.5)
    0.75
    
    >>> decay = Envelope([1, 0], times=2.0, curve=-3)
    >>> decay.at_time(0)
    1.0
    >>> decay.at_time(2.0)
    0.0
    """
    def __init__(self, values, times=1.0, curve=0.0, warp='lin',
                 normalize_values=False, normalize_times=False,
                 value_scale=1.0, time_scale=1.0):
        values = [_number(v) for v in values]
        time_scale = _number(time_scale)
        # An envelope interpolates BETWEEN breakpoints, so fewer than two of
        # them describes no segment. `Envelope([])` used to construct happily
        # and then raise IndexError on the first `at_time`, a page away from
        # the call that was actually wrong.
        n_segments = len(values) - 1
        if n_segments < 1:
            raise ValueError(
                f"values must have at least 2 breakpoints to define a "
                f"segment; got {len(values)}"
            )

        times_list = _per_segment(times)
        times_given_as_list = times_list is not None
        times = (times_list if times_given_as_list
                 else [_number(times)] * n_segments)
        curve_list = _per_segment(curve)
        curve_given_as_list = curve_list is not None
        curve = (curve_list if curve_given_as_list
                 else [_number(curve)] * n_segments)

        # A caller-supplied list has to match the segment count exactly. Too
        # many times silently LENGTHENED the envelope (total_time grew and the
        # surplus segments answered with the last value); too few silently
        # TRUNCATED it. A short curve list was the only loud one, and it was
        # loud late -- an IndexError from at_time, not from the constructor.
        if times_given_as_list and len(times) != n_segments:
            raise ValueError(
                f"times must have one entry per segment: got {len(times)} "
                f"times for {len(values)} values, which needs {n_segments}"
            )
        if curve_given_as_list and len(curve) != n_segments:
            raise ValueError(
                f"curve must have one entry per segment: got {len(curve)} "
                f"curve values for {len(values)} values, which needs "
                f"{n_segments}"
            )

        # Durations run forward. A negative one made the cumulative boundary
        # list non-monotonic, which both shortened total_time and left
        # bisect_left searching an unsorted sequence -- a wrong answer with no
        # error anywhere. `time_scale` is the same quantity through another
        # door: a negative scale built an envelope that refused every query,
        # including at_time(0). Zero is still allowed for both, because
        # apply_envelope reaches time_scale=0 for a zero-duration span.
        #
        # The tests are written `not (finite and >= 0)` rather than `< 0`
        # because `nan < 0` is False: a NaN time used to walk through and the
        # envelope then answered NaN to every query, including the
        # out-of-range ones it documents as refusals (RETRO-111). Infinity is
        # refused with it, because it reaches NaN one step later: a zero
        # segment times an infinite scale is NaN, and apply_envelope rescales
        # an infinite total by span / inf == 0.
        if not all(math.isfinite(t) and t >= 0 for t in times):
            raise ValueError(
                f"segment times must be finite and non-negative; got {times}"
            )
        if not (math.isfinite(time_scale) and time_scale >= 0):
            raise ValueError(
                f"time_scale must be finite and non-negative; got {time_scale}"
            )
        # A NaN or infinite curve makes every interior answer NaN
        # ((exp(inf * p) - 1) / (exp(inf) - 1) is inf / inf).
        if not all(math.isfinite(c) for c in curve):
            raise ValueError(f"curve values must be finite; got {curve}")
        if not math.isfinite(value_scale):
            raise ValueError(f"value_scale must be finite; got {value_scale}")

        values_as_given = list(values)

        if normalize_values and len(values) > 1:
            min_val = min(values)
            max_val = max(values)
            if max_val != min_val:
                values = [(v - min_val) / (max_val - min_val) for v in values]

        if value_scale != 1.0:
            values = [v * value_scale for v in values]

        # Checked AFTER the transforms, like the exp check below, and for the
        # same reason; the message quotes what the caller typed. A NaN value
        # answers NaN across both of its segments, and an infinite one answers
        # NaN wherever it is interpolated away from (inf + (0 - inf) * p).
        if not all(math.isfinite(v) for v in values):
            detail = f"got {values_as_given}"
            if values != values_as_given:
                detail += (
                    f", which becomes {values} after normalization/scaling"
                )
            raise ValueError(f"envelope values must be finite; {detail}")

        # Normalized in exact arithmetic, each quotient rounded once. Dividing
        # by a running float sum rounded twice, and a sum that overflowed to
        # inf turned every time into 0.0 (ENV-15).
        times_normalized = False
        if normalize_times and len(times) > 0:
            time_sum = sum(_exact(t) for t in times)
            if time_sum != 0:
                times = [float(_exact(t) / time_sum) for t in times]
                times_normalized = True

        if warp not in ('lin', 'exp'):
            raise ValueError(f"warp must be 'lin' or 'exp', got {warp!r}")
        if warp == 'exp' and any(v <= 0 for v in values):
            # Report what the caller typed. The check has to run AFTER
            # normalize_values/value_scale (a scale of -1 is exactly how a
            # positive list turns negative), but quoting only the rewritten
            # list named no number the caller had ever seen.
            detail = f"got {values_as_given}"
            if values != values_as_given:
                detail += (
                    f", which becomes {values} after normalization/scaling"
                )
            raise ValueError(
                "warp='exp' requires all envelope values to be strictly "
                f"positive; {detail}"
            )

        self._values = values
        self._times = times
        self._times_normalized = times_normalized
        self._curve = curve
        self._warp = warp
        self._time_scale = time_scale
        # Exact breakpoint offsets (before time_scale) that replace the sum
        # of ``times``; only ``pairs`` sets them (see there).
        self._exact_offsets = None
        self._at_time_cache: dict = {}
        # Built now rather than on the first query, so that a total no float
        # can hold is refused by the call that asked for it (see
        # _segment_state). Every query needs this state, so building it here
        # costs nothing extra.
        self._segment_state()

    @classmethod
    def perc(cls, attackTime=0.01, releaseTime=1.0, curve=-4.0, warp='lin', time_scale=1.0):
        """
        Create a percussive envelope: 0 -> 1 -> 0
        
        Parameters
        ----------
        attackTime : float, optional
            Duration of attack phase. Default is 0.01.
        releaseTime : float, optional
            Duration of release phase. Default is 1.0.
        curve : float, optional
            Curve shape for both segments. Default is -4.0.
        time_scale : float, optional
            Time scale factor. Default is 1.0.
            
        Returns
        -------
        Envelope
            A percussive envelope instance.
        """
        return cls(values=[0, 1, 0], times=[attackTime, releaseTime], curve=curve, warp=warp, time_scale=time_scale)
    
    @classmethod
    def adr(cls, attackTime=0.01, decayTime=0.3, decayLevel=0.5, releaseTime=1.0, curve=-4.0, warp='lin', time_scale=1.0):
        """
        Create an ADR envelope (3 segments): 0 -> 1 -> decayLevel -> 0
        
        Parameters
        ----------
        attackTime : float, optional
            Duration of attack phase. Default is 0.01.
        decayTime : float, optional
            Duration of decay phase. Default is 0.3.
        decayLevel : float, optional
            Level after decay. Default is 0.5.
        releaseTime : float, optional
            Duration of release phase. Default is 1.0.
        curve : float, optional
            Curve shape for all segments. Default is -4.0.
        time_scale : float, optional
            Time scale factor. Default is 1.0.
            
        Returns
        -------
        Envelope
            An ADR envelope instance.
        """
        return cls(values=[0, 1, decayLevel, 0], times=[attackTime, decayTime, releaseTime], curve=curve, warp=warp, time_scale=time_scale)
    
    @classmethod
    def adsr(cls, attackTime=0.01, decayTime=0.3, sustainTime=0.5, sustainLevel=0.5, releaseTime=1.0, curve=-4.0, warp='lin', time_scale=1.0):
        """
        Create an ADSR envelope (4 segments): 0 -> 1 -> sustainLevel (hold) -> 0
        
        Parameters
        ----------
        attackTime : float, optional
            Duration of attack phase. Default is 0.01.
        decayTime : float, optional
            Duration of decay phase. Default is 0.3.
        sustainTime : float, optional
            Duration of sustain phase. Default is 0.5.
        sustainLevel : float, optional
            Level during sustain. Default is 0.5.
        releaseTime : float, optional
            Duration of release phase. Default is 1.0.
        curve : float, optional
            Curve shape for all segments. Default is -4.0.
        time_scale : float, optional
            Time scale factor. Default is 1.0.
            
        Returns
        -------
        Envelope
            An ADSR envelope instance.
        """
        return cls(values=[0, 1, sustainLevel, sustainLevel, 0], times=[attackTime, decayTime, sustainTime, releaseTime], curve=curve, warp=warp, time_scale=time_scale)
    
    @classmethod
    def pairs(cls, pairs, curve=0.0, warp='lin', time_scale=1.0):
        """
        Create an envelope from (time, value) pairs.
        
        Parameters
        ----------
        pairs : list of tuples
            List of (time, value) pairs defining the envelope shape.
            Times should be absolute positions, not durations. The envelope
            starts at 0, so its breakpoints are the given times less the
            first one (times ``time_scale``), each rounded once: pairs
            starting at 0 have their breakpoints exactly at the given times,
            and ``at_time`` answers at each of them.
        curve : float, optional
            Curve shape for all segments. Default is 0.0 (linear).
        time_scale : float, optional
            Time scale factor. Default is 1.0.
            
        Returns
        -------
        Envelope
            An envelope instance defined by the given pairs.
            
        Examples
        --------
        >>> env = Envelope.pairs([(0, 0), (0.1, 1), (0.5, 0.5), (1.0, 0)])
        """
        sorted_pairs = sorted(pairs, key=lambda p: p[0])
        times_abs = [p[0] for p in sorted_pairs]
        values = [p[1] for p in sorted_pairs]
        durations = [times_abs[i+1] - times_abs[i] for i in range(len(times_abs)-1)]
        env = cls(values=values, times=durations, curve=curve, warp=warp, time_scale=time_scale)
        # The caller gave absolute times, so the breakpoints are those times
        # (less the first), not the float differences summed back up: those
        # need not land on them, and pairs ending at 3.857142857142857 used
        # to end at 3.8571428571428568 and refuse a query at their own last
        # time. `.times` keeps the float differences. The constructor has
        # already refused a non-finite difference, and every pair time is in
        # one, so each time here is finite.
        origin = _exact(times_abs[0])
        env._exact_offsets = [_exact(t) - origin for t in times_abs]
        del env.__dict__['_segment_state_cache']
        env._segment_state()
        return env
    
    # The three list accessors return COPIES (AUD-23). Handing out the
    # internal lists made `env.values[1] = 0.2` rewrite the envelope behind
    # both caches: times already queried kept their old answers, new times got
    # the new ones, and total_time stayed with the old boundaries -- one object
    # answering as two envelopes at once, with no error. Copies make the
    # documented immutability true, which is what the caches assume.
    @property
    def values(self):
        """List of breakpoint values (a copy)."""
        return list(self._values)
    
    @property
    def times(self):
        """List of segment durations (a copy)."""
        return list(self._times)
    
    @property
    def curve(self):
        """List of per-segment curve factors, 0 = linear (a copy)."""
        return list(self._curve)

    @property
    def warp(self):
        """Interpolation domain: ``'lin'`` or ``'exp'``."""
        return self._warp

    @property
    def time_scale(self):
        """Time scale factor applied to segment durations."""
        return self._time_scale
    
    def _segment_state(self):
        """Precomputed (scaled_times, cumulative_boundaries, total).

        Envelopes are immutable after construction (values/times/scale are
        only written in ``__init__``, and the public accessors hand out
        copies, so no caller can reach the lists), so this is computed once — at_time
        used to re-sum total_time twice and rebuild the scaled-times list
        on every call.

        Each boundary is the EXACT sum of the segment times before it, times
        ``time_scale``, rounded to a float once (ENV-15). A running float sum
        rounded at every step instead, so ten 0.1 s segments ended at
        0.9999999999999999 and the envelope refused ``at_time(1.0)``, its own
        endpoint. With ``normalize_times`` the times sum to exactly 1 by the
        documented contract, whatever each rounded quotient contributes, so
        the end is pinned there and nothing before it may pass it. An
        envelope built by ``pairs`` uses the exact offsets of the given
        absolute times instead of summing ``times``.

        ``scaled_times`` are the segment times times ``time_scale``, each
        rounded on its own. They can disagree with the difference of two
        boundaries by up to one unit in the last place of the segment's
        onset; ``_at_time_uncached`` says why that is bounded and why it is
        kept.

        Raises
        ------
        ValueError
            If the exact total exceeds the largest float. Each time can be
            finite while their sum, or the sum times ``time_scale``, is not
            (``times=[1e308, 1e308]``). The old float sum turned that into
            ``inf`` and answered queries with nonsense; rounding the exact
            sum raised OverflowError from every query instead. ``__init__``
            calls this, so the refusal comes from the constructor.
        """
        state = self.__dict__.get('_segment_state_cache')
        if state is None:
            if self._exact_offsets is not None:
                exact = list(self._exact_offsets)
            else:
                running = Fraction(0)
                exact = [running]
                for t in self._times:
                    running += _exact(t)
                    exact.append(running)
            if self._times_normalized:
                exact = [min(b, 1) for b in exact]
                exact[-1] = Fraction(1)
            scale = _exact(self._time_scale)
            exact = [b * scale for b in exact]
            # Times and scale are non-negative, so the last boundary is the
            # largest; if it fits, every boundary does.
            if exact[-1] > _FLOAT_MAX:
                raise ValueError(
                    "the envelope's total duration (the sum of its segment "
                    "times, times time_scale) must not exceed the largest "
                    f"float, {sys.float_info.max!r}; got "
                    f"times={self._times} and time_scale={self._time_scale}"
                )
            boundaries = [float(b) for b in exact]
            scaled = [t * self._time_scale for t in self._times]
            state = (scaled, boundaries, boundaries[-1])
            self.__dict__['_segment_state_cache'] = state
        return state

    @property
    def total_time(self):
        """Total duration of the envelope.

        The exact sum of the segment times, times ``time_scale``, rounded
        once: ten 0.1 s segments last exactly 1.0 s.

        With ``normalize_times=True`` it is exactly ``time_scale`` instead,
        because normalized times sum to 1 by contract. The rounded quotients
        stored in ``times`` need not sum to exactly 1 (49 equal segments of
        ``1 / 49`` sum to 0.9999999999999999), so an envelope rebuilt from
        ``times`` without ``normalize_times`` can end a rounding step away
        from this one. An envelope built by ``pairs`` ends at its last given
        time less its first, times ``time_scale``, rounded once; its
        ``times`` are float differences, and the same caveat applies.
        """
        return self._segment_state()[2]

    @property
    def breakpoint_times(self):
        """Cumulative time points for each breakpoint value.

        The same boundaries ``at_time`` searches, so the last one is
        ``total_time`` exactly.
        """
        return list(self._segment_state()[1])

    @property
    def normalized_times(self):
        """Cumulative breakpoint times normalized to the [0, 1] range."""
        total = self.total_time
        if total <= 0:
            return [0.0] * len(self._values)
        return [t / total for t in self.breakpoint_times]
    
    def at_time(self, time):
        """
        Get the envelope value at a specific time.

        Results are memoized on a per-instance cache keyed by the requested
        time, so repeated queries against the same envelope are O(1) after
        the first. The cache lifetime is bound to the envelope instance
        itself (unlike a module-level ``lru_cache``, which would keep every
        envelope alive for the life of the interpreter).

        Parameters
        ----------
        time : float
            Time point to query (must be within [0, total_time]).

        Returns
        -------
        float
            Interpolated envelope value at the given time.

        Raises
        ------
        ValueError
            If time is outside the envelope duration, or is NaN.
        """
        cached = self._at_time_cache.get(time)
        if cached is not None:
            return cached
        result = self._at_time_uncached(time)
        if len(self._at_time_cache) >= 1024:
            # bound the memo: linspace-style sweeps never repeat a key and
            # used to grow this dict without limit
            self._at_time_cache.clear()
        self._at_time_cache[time] = result
        return result

    def _at_time_uncached(self, time):
        scaled_times, boundaries, total = self._segment_state()

        # Written as a membership test, not `time < 0 or time > total`: both of
        # those are False for NaN, so a NaN query used to fall through and come
        # back as NaN instead of being refused.
        if not (0 <= time <= total):
            if time != time:
                raise ValueError(f"time must be a real number; got {time!r} (NaN)")
            raise ValueError(f"Time {time} is outside envelope duration [0, {total}]")
        if time == 0:
            value = self._values[0]
        elif time == total:
            value = self._values[-1]
        else:
            # First segment whose end boundary is >= time — identical to the
            # old linear scan's `time <= segment_end_time`, without rebuilding
            # the scaled-times list per call.
            #
            # The constructor now guarantees len(times) == len(values) - 1, so
            # `boundaries` has exactly len(values) entries and, for
            # 0 < time < total, `seg` can never reach len(values) - 1. The
            # `seg >= n_segments` fallback that used to sit here was only ever
            # reachable through an over-long `times` list, which is refused.
            seg = bisect_left(boundaries, time) - 1
            current_time = boundaries[seg]
            # bisect_left put `time` in (boundaries[seg], boundaries[seg + 1]],
            # but the progress divides by the segment's own rounded time. The
            # boundaries are exact sums rounded once, so the two can disagree
            # by up to one unit in the last place of the segment's onset. For
            # a segment shorter than that unit the ratio was unbounded:
            # 22206.46 on a 0..4 envelope, inf with a curve, OverflowError
            # with warp='exp', ZeroDivisionError where the scaled time
            # underflowed to 0.0. A query at or past the segment's own length
            # is at its end, so the progress stops at 1 and the answer stays
            # between the two breakpoint values.
            #
            # Dividing by boundaries[seg + 1] - boundaries[seg] would be one
            # rule instead of two, but it moves ordinary in-range answers by a
            # rounding step, and the lowering golden oracle pins one of them
            # (a pan of 0.8250000000000001 became 0.825). Capping changes only
            # the answers that used to overshoot.
            elapsed = time - current_time
            segment_duration = scaled_times[seg]
            if elapsed >= segment_duration:
                segment_progress = 1.0
            else:
                segment_progress = elapsed / segment_duration
            start_val = self._values[seg]
            end_val = self._values[seg + 1]
            curve_val = self._curve[seg]

            if curve_val == 0:
                progress = segment_progress
            else:
                # The one curve rule shared with line, map_curve and
                # DynamicRange: the direct formula wherever it is finite,
                # an overflow-free form where it is not (ENV-22).
                progress = _curve_progress(segment_progress, curve_val)

            if self._warp == 'exp':
                value = start_val * (end_val / start_val) ** progress
            else:
                value = start_val + (end_val - start_val) * progress

        # One coercion, at the return boundary, so every path answers in the
        # type the docstring promises. Before this the two endpoint branches
        # handed back whatever the caller put in `values` (an int stayed an
        # int) and the curved branch handed back a numpy scalar.
        return float(value)

    def sample(self, times):
        """
        Evaluate the envelope at each time in *times* (batch ``at_time``).

        Parameters
        ----------
        times : iterable of float
            Query times, each within ``[0, total_time]``.

        Returns
        -------
        list of float
            Envelope values, sample-for-sample identical to calling
            :meth:`at_time` per element (shared precomputed segment
            state; no per-call memoization traffic).

        Raises
        ------
        TypeError
            If *times* is not iterable, including a 0-d array. A scalar used
            to reach the list comprehension and surface as ``'float' object is
            not iterable``, which names neither the method nor the
            alternative; a 0-d array has ``__iter__`` and got past the old
            ``hasattr`` guard to ``iteration over a 0-d array`` (AF35-25).
        ValueError
            If any time is outside the envelope duration, or is NaN.
        """
        try:
            times = iter(times)
        except TypeError:
            raise TypeError(
                f"sample() expects an iterable of times, got "
                f"{type(times).__name__} ({times!r}); use at_time() for a "
                f"single time"
            ) from None
        at = self._at_time_uncached
        return [at(float(t)) for t in times]

    def __str__(self):
        def format_list(lst):
            if len(set(lst)) == 1:
                return lst[0]
            return lst
        
        effective_times = [t * self._time_scale for t in self._times]

        warp_str = f", warp='{self._warp}'" if self._warp != 'lin' else ""
        return f"Envelope(values={format_list(self._values)}, times={format_list(effective_times)}, curve={format_list(self._curve)}{warp_str})"

    def __repr__(self):
        return self.__str__()
