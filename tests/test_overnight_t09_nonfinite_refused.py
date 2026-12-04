"""F15 -- non-finite numbers are refused at the door in dynatos.

Docket rows: RETRO-111 and ENV-15 (``Envelope``), RETRO-112 (``freq_amp_scale``),
RETRO-113 (``DynamicRange``).

NaN compares false to everything, so every ``if x < 0: raise`` guard in these
classes let it through, and the value then came back out of every query as NaN
or as a plausible-looking wrong number. Infinity reaches NaN one arithmetic step
later (``inf * 0``, ``inf - inf``, ``inf / inf``), so it is refused with it.

The second half of ENV-15 is the endpoint: an envelope built from ten 0.1 s
segments, or with ``normalize_times=True``, reported a total of
0.9999999999999999 and refused ``at_time(1.0)``.

Expected values come from the rows, from the documented contract (normalized
times sum to 1), and from ``math.fsum`` as an independent, correctly rounded
summation -- never from running the code under test.
"""

import math
import sys
from fractions import Fraction

import pytest

from klotho.dynatos.dynamics import DynamicRange, freq_amp_scale
from klotho.dynatos.envelopes import Envelope

NAN = math.nan
INF = math.inf


# ---------------------------------------------------------------------------
# RETRO-111 / ENV-15: Envelope construction
# ---------------------------------------------------------------------------

class TestEnvelopeRefusesNonFiniteTimes:

    def test_nan_segment_time_is_refused(self):
        """RETRO-111's probe: it constructed and answered nan to every query."""
        with pytest.raises(ValueError, match="times"):
            Envelope([0, 100], times=[NAN])

    def test_nan_scalar_time_is_refused(self):
        with pytest.raises(ValueError, match="times"):
            Envelope([0, 1, 2], times=NAN)

    def test_nan_among_valid_times_is_refused(self):
        with pytest.raises(ValueError, match="times"):
            Envelope([0, 1, 2], times=[1, NAN])

    def test_infinite_segment_time_is_refused(self):
        """An infinite segment NaN-poisons the envelope the moment anything
        rescales it (``apply_envelope`` computes ``time_scale = span / total``,
        which is 0, and ``inf * 0`` is nan)."""
        with pytest.raises(ValueError, match="times"):
            Envelope([0, 1], times=[INF])

    def test_nan_time_scale_is_refused(self):
        with pytest.raises(ValueError, match="time_scale"):
            Envelope([0, 1], times=[1], time_scale=NAN)

    def test_infinite_time_scale_is_refused(self):
        """Measured on the unfixed code: total_time was nan (``0 * inf``)."""
        with pytest.raises(ValueError, match="time_scale"):
            Envelope([0, 1, 2], times=[0, 1], time_scale=INF)

    def test_pairs_with_a_nan_time_is_refused(self):
        with pytest.raises(ValueError, match="times"):
            Envelope.pairs([(0, 0), (NAN, 1)])

    def test_finite_zero_and_positive_times_still_construct(self):
        """Guard: zero is still allowed (apply_envelope reaches it)."""
        env = Envelope([0, 1, 2], times=[0, 1], time_scale=0)
        assert env.total_time == 0.0


class TestEnvelopeRefusesNonFiniteValuesAndCurves:

    def test_nan_value_is_refused(self):
        with pytest.raises(ValueError, match="values"):
            Envelope([0, NAN], times=[1])

    def test_infinite_value_is_refused(self):
        """[inf, 0] answered nan in the interior (``inf + (0 - inf) * p``)."""
        with pytest.raises(ValueError, match="values"):
            Envelope([INF, 0], times=[1])

    def test_nan_value_scale_is_refused(self):
        with pytest.raises(ValueError, match="value_scale"):
            Envelope([0, 1], times=[1], value_scale=NAN)

    def test_nan_curve_is_refused(self):
        with pytest.raises(ValueError, match="curve"):
            Envelope([0, 1], times=[1], curve=NAN)

    def test_nan_curve_in_a_list_is_refused(self):
        with pytest.raises(ValueError, match="curve"):
            Envelope([0, 1, 0], times=[1, 1], curve=[0, NAN])

    def test_infinite_curve_is_refused(self):
        """``(exp(inf * p) - 1) / (exp(inf) - 1)`` is inf/inf = nan."""
        with pytest.raises(ValueError, match="curve"):
            Envelope([0, 1], times=[1], curve=INF)


class TestEnvelopeRefusesNanQueries:

    def test_at_time_nan_is_refused(self):
        """ENV-15's probe: ``Envelope([0,1], times=[1]).at_time(nan)`` was nan."""
        env = Envelope([0, 1], times=[1])
        with pytest.raises(ValueError):
            env.at_time(NAN)

    def test_sample_with_a_nan_is_refused(self):
        env = Envelope([0, 1], times=[1])
        with pytest.raises(ValueError):
            env.sample([0.0, NAN, 1.0])

    def test_out_of_range_query_still_raises(self):
        """Guard: the documented refusal is unchanged for finite times."""
        env = Envelope([0, 1], times=[1])
        with pytest.raises(ValueError, match="outside envelope duration"):
            env.at_time(1e9)


# ---------------------------------------------------------------------------
# ENV-15: the envelope's own endpoint
# ---------------------------------------------------------------------------

class TestEnvelopeAnswersAtItsOwnEndpoint:

    def test_normalized_total_time_is_exactly_one(self):
        """The docstring: normalize_times makes the times 'sum to 1'."""
        env = Envelope(list(range(11)), times=[1] * 10, normalize_times=True)
        assert env.total_time == 1.0

    def test_normalized_envelope_answers_at_one(self):
        """ENV-15's probe raised 'outside envelope duration [0, 0.9999999999999999]'.
        The value at the end is the last breakpoint, 10."""
        env = Envelope(list(range(11)), times=[1] * 10, normalize_times=True)
        assert env.at_time(1.0) == 10.0

    @pytest.mark.parametrize("n", range(1, 101))
    def test_every_normalized_envelope_ends_at_exactly_one(self, n):
        """By the contract, for any segment count, not only the probe's ten."""
        env = Envelope(list(range(n + 1)), times=[1] * n, normalize_times=True)
        assert env.total_time == 1.0
        assert env.at_time(1.0) == float(n)

    def test_normalized_total_with_time_scale_is_the_scale(self):
        """Times summing to 1, scaled by 2.5, last 2.5."""
        env = Envelope([0, 1, 2], times=[1, 2], normalize_times=True,
                       time_scale=2.5)
        assert env.total_time == 2.5
        assert env.at_time(2.5) == 2.0

    def test_normalized_times_are_the_exact_quotients(self):
        """Three equal segments are a third each. The exact quotient of the
        double 0.1 by three of them is 1/3, so each time is the double
        nearest 1/3."""
        env = Envelope([0, 1, 2, 3], times=[0.1] * 3, normalize_times=True)
        assert env.times == [1 / 3] * 3

    def test_normalizing_huge_times_does_not_collapse_them(self):
        """Two equal segments are a half each, however large. A float sum of
        1e308 + 1e308 overflowed to inf and turned both into 0.0."""
        env = Envelope([0, 1, 2], times=[1e308, 1e308], normalize_times=True)
        assert env.times == [0.5, 0.5]
        assert env.at_time(0.5) == 1.0

    def test_ten_tenths_total_is_the_correctly_rounded_sum(self):
        """math.fsum is the independent oracle: the correctly rounded sum of
        the ten doubles nearest 0.1 is 1.0."""
        assert math.fsum([0.1] * 10) == 1.0
        env = Envelope(list(range(11)), times=[0.1] * 10)
        assert env.total_time == 1.0

    def test_ten_tenths_envelope_answers_at_one(self):
        env = Envelope(list(range(11)), times=[0.1] * 10)
        assert env.at_time(1.0) == 10.0

    @pytest.mark.parametrize("times", [
        [0.1, 0.2, 0.3],
        [0.1] * 10,
        [0.7, 0.1, 0.1, 0.1],
        [1 / 3, 1 / 3, 1 / 3],
        [0.05] * 20,
        [0.3, 0.6, 0.1],
    ])
    def test_total_and_breakpoints_match_fsum(self, times):
        env = Envelope(list(range(len(times) + 1)), times=times)
        assert env.total_time == math.fsum(times)
        assert env.breakpoint_times == [math.fsum(times[:k])
                                        for k in range(len(times) + 1)]

    def test_breakpoint_times_end_where_total_time_ends(self):
        env = Envelope(list(range(11)), times=[1] * 10, normalize_times=True,
                       time_scale=0.3)
        assert env.breakpoint_times[-1] == env.total_time

    def test_normalized_times_end_at_exactly_one(self):
        env = Envelope(list(range(11)), times=[0.1] * 10)
        assert env.normalized_times[-1] == 1.0

    def test_total_time_docstring_states_the_normalize_times_pin(self):
        """With normalize_times the total is time_scale by contract, which is
        not always the exact sum of the rounded quotients in ``.times``.

        Forty-nine equal segments are each the double nearest 1/49 (Python's
        ``1 / 49`` is correctly rounded), and forty-nine of those sum exactly
        to a number that rounds to 0.9999999999999999, not 1.0. The
        docstring said the total was that exact sum, rounded once; it has to
        name the normalize_times exception (review round 1, D2)."""
        quotient = 1 / 49
        assert float(Fraction(quotient) * 49) == 0.9999999999999999
        env = Envelope(list(range(50)), times=[1] * 49, normalize_times=True)
        assert env.times == [quotient] * 49
        assert env.total_time == 1.0
        assert 'normalize_times' in Envelope.total_time.__doc__


class TestEnvelopeTotalMustBeAFloat:
    """Finite segment times can still sum, or scale, past the largest float.
    The envelope accepted them and then raised OverflowError ('integer
    division result too large for a float') from total_time, breakpoint_times
    and every query (review round 1, D1)."""

    def test_times_whose_sum_passes_the_largest_float_are_refused(self):
        with pytest.raises(ValueError, match='largest float'):
            Envelope([0, 1, 2], times=[1e308, 1e308])

    def test_a_scale_that_carries_the_total_past_it_is_refused(self):
        with pytest.raises(ValueError, match='largest float'):
            Envelope([0, 1], times=[1e300], time_scale=1e10)

    def test_a_total_of_exactly_the_largest_float_still_builds(self):
        """Half of the largest double is exact (an exponent shift), so two
        halves sum to it exactly, with nothing to round."""
        half = sys.float_info.max / 2
        env = Envelope([0, 1, 2], times=[half, half])
        assert env.total_time == sys.float_info.max
        assert env.breakpoint_times == [0.0, half, sys.float_info.max]
        assert env.at_time(half) == 1.0

    def test_normalized_huge_times_are_not_refused(self):
        """Normalized, the total is time_scale, however large the inputs."""
        env = Envelope([0, 1, 2], times=[1e308, 1e308], normalize_times=True,
                       time_scale=4.0)
        assert env.total_time == 4.0


class TestEnvelopeProgressStaysInsideItsSegment:
    """An envelope interpolates BETWEEN its breakpoints, so no query may
    answer outside the values it was given.

    at_time found the segment among boundaries that are exact sums rounded
    once, but divided by the segment's own time rounded on its own. For a
    segment shorter than one unit in the last place of its onset the two
    rules disagree by a whole unit, and the progress through the segment was
    unbounded: 22206.46 on a 0..4 envelope, inf with a curve, OverflowError
    with warp='exp' (review round 2, D3).

    The hand arithmetic behind the probe: 0.7 + 0.6 as doubles sums exactly
    to the midpoint between 1.2999999999999998 and 1.3, which rounds to even
    (1.2999999999999998); adding the 1e-20 segment lifts the exact sum above
    the midpoint, so the next breakpoint is 1.3. A query at 1.3 is therefore
    the end of the 1e-20 segment, whose end value is 3."""

    TIMES = [0.7, 0.6, 1e-20, 0.5]

    def test_the_probe_breakpoints_are_the_rounded_exact_sums(self):
        """Oracle check, independent of Klotho."""
        assert math.fsum([0.7, 0.6]) == 1.2999999999999998
        assert math.fsum([0.7, 0.6, 1e-20]) == 1.3

    def test_linear_query_at_the_end_of_a_sub_ulp_segment(self):
        env = Envelope([0, 1, 2, 3, 4], times=self.TIMES)
        assert env.at_time(1.3) == 3.0

    def test_curved_query_at_the_end_of_a_sub_ulp_segment(self):
        """Measured on the round-1 fix: inf."""
        env = Envelope([0, 1, 2, 3, 4], times=self.TIMES, curve=4)
        assert env.at_time(1.3) == pytest.approx(3.0, rel=1e-12)

    def test_exp_warp_query_at_the_end_of_a_sub_ulp_segment(self):
        """Measured on the round-1 fix: OverflowError (34, 'Result too
        large')."""
        env = Envelope([1, 2, 3, 4, 5], times=self.TIMES, warp='exp')
        assert env.at_time(1.3) == pytest.approx(4.0, rel=1e-12)

    def test_subnormal_segment_after_a_half_ulp_one(self):
        """1 + 2**-53 is a tie and rounds to 1.0; adding 5e-324 lifts it to
        the next double, 1.0000000000000002, the end of the 5e-324 segment
        (end value 3). Measured on the round-1 fix: 4.49e307."""
        times = [1.0, 2.0 ** -53, 5e-324, 1.0]
        assert math.fsum(times[:3]) == math.nextafter(1.0, 2.0)
        env = Envelope([0, 1, 2, 3, 4], times=times)
        assert env.at_time(math.nextafter(1.0, 2.0)) == 3.0

    def test_a_segment_whose_scaled_time_underflows_to_zero(self):
        """The same times at half speed: 5e-324 * 0.5 rounds (to even) to
        0.0, yet the exact boundaries still step from 0.5 to the next double
        up, so the 5e-324 segment has a query, at its end (end value 3)."""
        times = [1.0, 2.0 ** -53, 5e-324, 1.0]
        assert 5e-324 * 0.5 == 0.0
        end = float(sum(map(Fraction, times[:3])) * Fraction(1, 2))
        assert end == math.nextafter(0.5, 1.0)
        env = Envelope([0, 1, 2, 3, 4], times=times, time_scale=0.5)
        assert env.at_time(end) == 3.0

    def test_ordinary_answers_are_unchanged(self):
        """Guard: capping the progress at 1 changes no answer that was
        already inside its segment. The lowering golden oracle pins one such
        answer; these are hand-checkable ones (a third of the way up a 0..3
        ramp is 1)."""
        env = Envelope([0.0, 3.0, 0.0], times=[3.0, 3.0])
        assert env.at_time(1.0) == 1.0
        assert env.at_time(4.5) == 1.5

    def test_no_query_leaves_the_breakpoint_values(self):
        """A grid of ordinary times with one sub-ulp segment, queried at every
        breakpoint and three doubles either side of it. Measured on the
        round-1 fix: 240 of the 1452 envelopes answered outside their values
        (or raised); the code before round 0 answered inside on all of them."""
        bases = [k / 10 for k in range(1, 12)]
        failures = []
        for a in bases:
            for b in bases:
                for tiny in (1e-17, 1e-18, 1e-19, 1e-20):
                    for kwargs, values in (({}, [0, 1, 2, 3, 4]),
                                           ({'curve': 4}, [0, 1, 2, 3, 4]),
                                           ({'warp': 'exp'}, [1, 2, 3, 4, 5])):
                        env = Envelope(values, times=[a, b, tiny, 0.5],
                                       **kwargs)
                        lo, hi = min(values), max(values)
                        for q in self._queries(env):
                            try:
                                v = env.at_time(q)
                            except (OverflowError, ZeroDivisionError) as exc:
                                failures.append((a, b, tiny, kwargs, q, exc))
                                continue
                            if not lo * (1 - 1e-12) <= v <= hi * (1 + 1e-12):
                                failures.append((a, b, tiny, kwargs, q, v))
        assert failures == []

    @staticmethod
    def _queries(env):
        out = set()
        for bt in env.breakpoint_times:
            for direction in (-1.0, 9.0):
                x = bt
                for _ in range(4):
                    out.add(x)
                    x = math.nextafter(x, direction)
        return sorted(q for q in out if 0 <= q <= env.total_time)


class TestEnvelopePairsEndAtTheirGivenTimes:
    """``Envelope.pairs`` takes absolute times, so a caller naturally queries
    them. It differenced them in floating point and the envelope summed the
    differences back up, which need not land on the times given:
    pairs ending at 3.857142857142857 reported a total of 3.8571428571428568
    and refused a query at their own last time (review round 2, D4)."""

    PAIRS = [(0, 0), (1.7, 1), (3.7, 2), (3.857142857142857, 3)]

    def test_total_time_is_the_last_given_time(self):
        env = Envelope.pairs(self.PAIRS)
        assert env.total_time == 3.857142857142857

    def test_the_last_given_time_answers_the_last_value(self):
        env = Envelope.pairs(self.PAIRS)
        assert env.at_time(3.857142857142857) == 3.0

    def test_breakpoint_times_are_the_given_times(self):
        env = Envelope.pairs(self.PAIRS)
        assert env.breakpoint_times == [0, 1.7, 3.7, 3.857142857142857]

    def test_time_scale_scales_the_given_times(self):
        """Doubling a double is exact, so the expected values are too."""
        env = Envelope.pairs(self.PAIRS, time_scale=2.0)
        assert env.breakpoint_times == [0, 3.4, 7.4, 7.714285714285714]
        assert env.at_time(7.714285714285714) == 3.0

    def test_an_origin_other_than_zero_is_subtracted_exactly(self):
        """The envelope starts at 0, so each breakpoint is the given time
        minus the first one, computed exactly and rounded once. From 0.1 to
        1.1 is 1.0; the float differences summed back up gave
        1.0000000000000002 (measured on the round-1 fix)."""
        pairs = [(0.1, 0), (1 / 7, 1), (1.1, 2)]
        expected = [float(Fraction(t) - Fraction(0.1)) for t, _ in pairs]
        assert expected[-1] == 1.0
        env = Envelope.pairs(pairs)
        assert env.breakpoint_times == expected
        assert env.total_time == 1.0
        assert env.at_time(1.0) == 2.0

    def test_times_are_still_the_float_differences(self):
        """Guard: the public ``times`` (segment durations) are unchanged."""
        env = Envelope.pairs(self.PAIRS)
        assert env.times == [1.7 - 0, 3.7 - 1.7, 3.857142857142857 - 3.7]

    def test_every_given_time_answers_its_value(self):
        """A seeded grid of absolute times built from tenths, thirds and
        sevenths, starting at 0. Measured: the code before round 0 refused the
        last time 556 times in 20000 and the round-1 fix 312 times; this
        smaller grid fails on both."""
        import random
        rng = random.Random(20261204)
        failures = []
        for _ in range(3000):
            k = rng.randint(1, 6)
            pts = sorted({0.0} | {rng.randint(1, 60) / rng.choice([10, 3, 7])
                                  for _ in range(k)})
            env = Envelope.pairs([(t, i) for i, t in enumerate(pts)])
            if env.breakpoint_times != pts:
                failures.append(('breakpoints', pts))
            for i, t in enumerate(pts):
                try:
                    if env.at_time(t) != i:
                        failures.append(('value', pts, t))
                except ValueError:
                    failures.append(('refused', pts, t))
        assert failures == []


# ---------------------------------------------------------------------------
# RETRO-112: freq_amp_scale
# ---------------------------------------------------------------------------

class TestFreqAmpScaleRefusesNonFinite:

    def test_nan_freq_is_refused(self):
        """It returned 0.0025, 40 dB under the true answer, with nothing red."""
        with pytest.raises(ValueError, match="freq"):
            freq_amp_scale(NAN, -12, -60)

    def test_negative_freq_is_refused(self):
        with pytest.raises(ValueError, match="freq"):
            freq_amp_scale(-100, -12, -60)

    def test_infinite_freq_is_refused(self):
        with pytest.raises(ValueError, match="freq"):
            freq_amp_scale(INF, -12, -60)

    def test_nan_min_db_is_refused(self):
        """``nan >= 0`` is False, so the AUD-104 guard let it through."""
        with pytest.raises(ValueError, match="min_db"):
            freq_amp_scale(440, -12, min_db=NAN)

    def test_minus_infinity_min_db_is_refused(self):
        """range_db = inf, so the phon estimate was inf/inf = nan and picked a
        curve silently."""
        with pytest.raises(ValueError, match="min_db"):
            freq_amp_scale(440, -12, min_db=-INF)

    def test_plus_infinity_db_level_is_refused(self):
        """It returned an infinite amplitude."""
        with pytest.raises(ValueError, match="db_level"):
            freq_amp_scale(440, INF, -60)

    def test_nan_db_level_is_refused(self):
        """Guard: already refused downstream by dbamp (AUD-105)."""
        with pytest.raises(ValueError):
            freq_amp_scale(440, NAN, -60)

    def test_minus_infinity_db_level_is_silence(self):
        """Guard: -inf dB is silence in this package's domain contract
        (amplitude.py), so it maps to an amplitude of exactly 0."""
        assert freq_amp_scale(440, -INF, -60) == 0.0

    def test_unity_point_still_answers(self):
        """Guard: at 1 kHz the scaling curve is 1.0, so the answer is
        dbamp(-12) = 10 ** (-12 / 20)."""
        assert freq_amp_scale(1000, -12, -60) == pytest.approx(10 ** (-12 / 20))


# ---------------------------------------------------------------------------
# RETRO-113: DynamicRange
# ---------------------------------------------------------------------------

class TestDynamicRangeRefusesNonFinite:

    def test_nan_min_dynamic_is_refused(self):
        """RETRO-113's probe: every .db in the range was nan."""
        with pytest.raises(ValueError, match="min_dynamic"):
            DynamicRange(min_dynamic=NAN)

    def test_nan_max_dynamic_is_refused(self):
        with pytest.raises(ValueError, match="max_dynamic"):
            DynamicRange(max_dynamic=NAN)

    def test_minus_infinity_min_dynamic_is_refused(self):
        """-inf + 0 * inf is nan: every marking came out nan."""
        with pytest.raises(ValueError, match="min_dynamic"):
            DynamicRange(min_dynamic=-INF)

    def test_infinite_max_dynamic_is_refused(self):
        with pytest.raises(ValueError, match="max_dynamic"):
            DynamicRange(max_dynamic=INF)

    def test_nan_curve_is_refused(self):
        with pytest.raises(ValueError, match="curve"):
            DynamicRange(curve=NAN)

    def test_infinite_curve_is_refused(self):
        with pytest.raises(ValueError, match="curve"):
            DynamicRange(curve=INF)

    def test_default_range_still_builds(self):
        """Guard: the docstring example, by hand: -60 + (5/7) * 57."""
        dr = DynamicRange()
        assert dr['f'].db == pytest.approx(-60 + (5 / 7) * 57)
