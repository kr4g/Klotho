"""Overnight T22: dynatos contracts (docket rows AUD-23, AF35-25, ENV-22, ENV-26).

Every expected value below comes from the row text or a hand calculation; the
ENV-22 curve values come from an independent arbitrary-precision evaluation of
the curve formula with ``decimal``, never from the code under test.
"""

from decimal import Decimal, localcontext

import numpy as np
import pytest

from klotho.dynatos.dynamics import DynamicRange
from klotho.dynatos.envelopes import Envelope
from klotho.dynatos.envelopes.utils.curves import line, map_curve


# ---------------------------------------------------------------------------
# AUD-23: the class docstring says the envelope is immutable after
# construction, and the two caches rely on it. The public lists must therefore
# be copies: writing through them must not change any answer.
# ---------------------------------------------------------------------------

class TestAUD23EnvelopeAccessorsAreCopies:

    def test_writing_through_values_does_not_change_the_envelope(self):
        env = Envelope([0, 1, 0], times=[1, 1])
        env.at_time(0.5)  # warm the at_time cache, as in the row
        env.values[1] = 0.2
        assert env.values == [0, 1, 0]
        # Hand: 0 -> 1 linearly over the first second, so t = 0.25 is 0.25.
        # The live list answered 0.05 here (0.2 * 0.25), while the cached
        # t = 0.5 still answered 0.5: a hybrid of two envelopes.
        assert env.at_time(0.25) == 0.25

    def test_writing_through_times_does_not_change_the_envelope(self):
        env = Envelope([0, 1, 0], times=[1, 1])
        env.times[0] = 5
        assert env.times == [1, 1]
        # Hand: segments of 1 s and 1 s; t = 1.5 is halfway down from 1 to 0.
        assert env.at_time(1.5) == 0.5

    def test_writing_through_curve_does_not_change_the_envelope(self):
        env = Envelope([0, 1, 0], times=[1, 1], curve=0)
        env.curve[0] = -4
        assert env.curve == [0, 0]
        # Hand: a linear first segment answers 0.5 at its midpoint.
        assert env.at_time(0.5) == 0.5

    def test_accessors_still_return_lists(self):
        env = Envelope([0, 1, 0], times=[1, 1], curve=[2, -2])
        assert isinstance(env.values, list)
        assert isinstance(env.times, list)
        assert isinstance(env.curve, list)


# ---------------------------------------------------------------------------
# AF35-25: an ndarray must go through the same one-entry-per-segment check as
# a list, and sample() must refuse a 0-d array with its own message.
# ---------------------------------------------------------------------------

class TestAF3525NdarrayArguments:

    def test_short_ndarray_times_is_refused_by_the_length_check(self):
        with pytest.raises(ValueError, match="one entry per segment"):
            Envelope([0, 1, 2, 3], times=np.array([1.0]))

    def test_long_ndarray_times_is_refused_by_the_length_check(self):
        with pytest.raises(ValueError, match="one entry per segment"):
            Envelope([0, 1, 2], times=np.array([1.0, 1.0, 1.0]))

    def test_ndarray_times_of_the_right_length_builds_the_envelope(self):
        env = Envelope([0, 1, 2, 3], times=np.array([1.0, 2.0, 3.0]))
        # Hand: 1 + 2 + 3 = 6 s; t = 2 is halfway through the 1 -> 2 segment
        # that runs from t = 1 to t = 3.
        assert env.total_time == 6.0
        assert env.at_time(2.0) == 1.5

    def test_short_ndarray_curve_is_refused_by_the_length_check(self):
        with pytest.raises(ValueError, match="one entry per segment"):
            Envelope([0, 1, 2, 3], curve=np.array([0.0]))

    def test_ndarray_curve_of_the_right_length_builds_the_envelope(self):
        env = Envelope([0, 1, 0], times=[1, 1], curve=np.array([0.0, 0.0]))
        assert env.at_time(0.5) == 0.5

    def test_sample_refuses_a_zero_d_array_with_its_own_message(self):
        env = Envelope([0, 1, 0], times=[1, 1])
        with pytest.raises(TypeError, match=r"at_time\(\)"):
            env.sample(np.array(0.5))


# ---------------------------------------------------------------------------
# ENV-22: the curve formula (exp(c t) - 1) / (exp(c) - 1) overflows to
# inf / inf = NaN once exp(c) passes the largest float (c > ~709.78).
# ---------------------------------------------------------------------------

def _shape_exact(t, c):
    """(exp(c t) - 1) / (exp(c) - 1) in 1000-digit decimal arithmetic."""
    with localcontext() as ctx:  # leave the process-wide precision alone
        ctx.prec = 1000
        t, c = Decimal(str(t)), Decimal(str(c))
        return float(((c * t).exp() - 1) / (c.exp() - 1))


class TestENV22CurveOverflow:

    @pytest.mark.parametrize("curve", [710.0, 1000.0, 1e6])
    def test_line_with_a_large_curve_has_no_nan(self, curve):
        got = line(0.0, 1.0, 5, curve=curve)
        assert not np.any(np.isnan(got))

    def test_line_with_a_large_curve_matches_the_exact_formula(self):
        got = line(0.0, 1.0, 5, curve=1000.0)
        want = [_shape_exact(t, 1000.0) for t in (0, 0.25, 0.5, 0.75, 1)]
        assert got[-1] == 1.0
        assert list(got) == pytest.approx(want, rel=1e-9, abs=0)

    def test_map_curve_with_a_large_curve_reaches_the_top_of_the_range(self):
        # Hand: the top of in_range normalizes to 1, and every curve maps
        # 1 to 1, so the result is out_range[1].
        assert map_curve(10, (0, 10), (0, 1), curve=1000.0) == 1.0

    def test_map_curve_with_a_large_curve_matches_the_exact_formula(self):
        got = map_curve(np.array([0, 5, 9, 10]), (0, 10), (0, 1), curve=800.0)
        want = [_shape_exact(t, 800.0) for t in (0, 0.5, 0.9, 1)]
        assert list(got) == pytest.approx(want, rel=1e-9, abs=0)

    def test_a_tiny_curve_is_linear_not_nan(self):
        # Hand: (exp(c t) - 1) / (exp(c) - 1) -> t as c -> 0. In floats,
        # exp(1e-17) - 1 is exactly 0, so the old formula answered 0 / 0.
        assert list(line(0.0, 1.0, 5, curve=1e-17)) == pytest.approx(
            [0.0, 0.25, 0.5, 0.75, 1.0], rel=1e-12, abs=1e-15)
        assert map_curve(5, (0, 10), (0, 1), curve=1e-17) == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# ENV-26: a dynamic range runs from the quietest marking to the loudest, so
# min_dynamic must be strictly below max_dynamic.
# ---------------------------------------------------------------------------

class TestENV26DynamicRangeOrder:

    def test_inverted_range_is_refused(self):
        with pytest.raises(ValueError, match="min_dynamic"):
            DynamicRange(min_dynamic=-3, max_dynamic=-60)

    def test_flat_range_is_refused(self):
        with pytest.raises(ValueError, match="min_dynamic"):
            DynamicRange(min_dynamic=-10, max_dynamic=-10)

    def test_an_ordinary_range_still_builds_and_increases(self):
        dr = DynamicRange(min_dynamic=-60, max_dynamic=-3)
        dbs = [dr[m].db for m in ('ppp', 'pp', 'p', 'mp', 'mf', 'f', 'ff', 'fff')]
        assert dbs == sorted(dbs) and len(set(dbs)) == 8


# ---------------------------------------------------------------------------
# Review round 1, D1 (AUD-23 for 0-d arrays): a 0-d ndarray is one mutable
# number. Stored as given, the caller's own array sat inside the "immutable"
# envelope (shared by every segment for times/curve), so writing into it
# changed the envelope behind both caches -- the same hybrid AUD-23 names.
# ---------------------------------------------------------------------------

class TestD1ZeroDArraysAreNotKeptLive:

    def test_caller_writing_its_zero_d_curve_changes_nothing(self):
        c = np.array(0.0)
        env = Envelope([0, 1, 0], times=[1, 1], curve=c)
        assert env.at_time(0.5) == 0.5  # warm the cache
        c[()] = -4.0
        # Hand: curve 0 is linear, so t = 0.25 on the 0 -> 1 rise is 0.25.
        # The live array answered 0.6439 here while t = 0.5 stayed cached.
        assert env.at_time(0.25) == 0.25
        assert env.curve == [0.0, 0.0]

    def test_writing_into_the_curve_accessor_element_changes_nothing(self):
        env = Envelope([0, 1, 0], times=[1, 1], curve=np.array(0.0))
        env.at_time(0.5)
        element = env.curve[0]
        if isinstance(element, np.ndarray):
            element[()] = -4.0
        assert env.curve == [0.0, 0.0]
        assert env.at_time(0.25) == 0.25

    def test_caller_writing_its_zero_d_times_changes_nothing(self):
        t = np.array(1.0)
        env = Envelope([0, 1, 0], times=t)
        t[()] = 5.0
        # Hand: two 1 s segments; t = 1.5 is halfway down from 1 to 0.
        assert env.times == [1.0, 1.0]
        assert env.total_time == 2.0
        assert env.at_time(1.5) == 0.5

    def test_zero_d_elements_inside_lists_are_not_kept_live(self):
        v = np.array(1.0)
        t0 = np.array(1.0)
        c0 = np.array(0.0)
        env = Envelope([0, v, 0], times=[t0, 1], curve=[c0, 0])
        assert env.at_time(0.5) == 0.5
        v[()] = 0.2
        t0[()] = 5.0
        c0[()] = -4.0
        # Hand: unchanged envelope 0 -> 1 -> 0 over 1 s + 1 s, linear.
        assert env.values == [0, 1.0, 0]
        assert env.times == [1.0, 1]
        assert env.curve == [0.0, 0]
        assert env.at_time(0.25) == 0.25
        assert env.total_time == 2.0


# ---------------------------------------------------------------------------
# Review round 1, D2 (ENV-22 everywhere the curve formula lives): Envelope and
# DynamicRange evaluate the same (exp(c t) - 1) / (exp(c) - 1) as line and
# map_curve, and must not answer NaN where those two answer a number.
# Expected values come from _shape_exact (1000-digit decimal), never the code.
# ---------------------------------------------------------------------------

class TestD2CurveRuleIsOneRule:

    @pytest.mark.parametrize("curve", [710.0, 1000.0, -1000.0])
    def test_envelope_at_time_with_a_large_curve_matches_the_exact_formula(self, curve):
        env = Envelope([0, 1], times=1, curve=curve)
        for t in (0.25, 0.5, 0.9):
            assert env.at_time(t) == pytest.approx(_shape_exact(t, curve), rel=1e-9, abs=0)
        assert env.at_time(1.0) == 1.0

    def test_envelope_sample_with_a_large_curve_has_no_nan(self):
        env = Envelope([0, 1, 0], times=[1, 1], curve=1000.0)
        assert not any(np.isnan(env.sample([0.1, 0.5, 0.9, 1.5, 1.9])))

    def test_envelope_with_a_tiny_curve_is_linear_not_nan(self):
        # Hand: the shape tends to t as the curve tends to 0.
        env = Envelope([0, 1], times=1, curve=1e-17)
        assert env.at_time(0.25) == pytest.approx(0.25, rel=1e-12)

    @pytest.mark.parametrize("curve", [1000.0, -1000.0, 1e-17])
    def test_dynamic_range_markings_with_an_extreme_curve_match_the_exact_formula(self, curve):
        dr = DynamicRange(curve=curve)  # -60 .. -3 dB, 8 markings ppp..fff
        marks = ('ppp', 'pp', 'p', 'mp', 'mf', 'f', 'ff', 'fff')
        for i, m in enumerate(marks):
            want = -60.0 + _shape_exact(i / 7, curve) * 57.0
            assert float(dr[m].db) == pytest.approx(want, rel=1e-9, abs=1e-12)

    @pytest.mark.parametrize("curve", [1000.0, -1000.0, 1e-17])
    def test_dynamic_range_at_with_an_extreme_curve_matches_the_exact_formula(self, curve):
        dr = DynamicRange(curve=curve)
        want = -60.0 + _shape_exact(0.9, curve) * 57.0
        assert float(dr.at(0.9).db) == pytest.approx(want, rel=1e-9, abs=1e-12)


# ---------------------------------------------------------------------------
# Review round 2, D3: the DynamicRange plot draws the same curve as the
# DynamicRange it plots. It used its own copy of the formula, which gives NaN
# at extreme curves where DynamicRange now answers a number; matplotlib drops
# NaN segments silently, so part of the curve went missing from the figure.
# Expected values come from _shape_exact, never the code under test.
# ---------------------------------------------------------------------------

class TestD3DynamicRangePlotDrawsTheSameCurve:

    @staticmethod
    def _plotted_curve(dr, resolution=50):
        matplotlib = pytest.importorskip("matplotlib")
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from klotho.semeios.visualization.plots import _plot_dynamic_range
        plt.close("all")
        try:
            _plot_dynamic_range(dr, resolution=resolution)
            ax = plt.gcf().axes[0]
            # The curve is drawn as resolution-1 two-point segments; the
            # marker guides are vertical (x0 == x1) and are skipped.
            segs = [ln for ln in ax.lines
                    if len(ln.get_xdata()) == 2
                    and ln.get_xdata()[0] != ln.get_xdata()[1]]
            xs = np.array([ln.get_xdata()[0] for ln in segs], dtype=float)
            ys = np.array([ln.get_ydata()[0] for ln in segs], dtype=float)
        finally:
            plt.close("all")
        return xs, ys

    @pytest.mark.parametrize("curve", [1000.0, -1000.0, 1e-17, 3.0, -2.0])
    def test_plotted_db_curve_matches_the_exact_formula(self, curve):
        dr = DynamicRange(curve=curve)  # -60 .. -3 dB
        xs, ys = self._plotted_curve(dr)
        assert len(xs) == 49
        assert not np.isnan(ys).any()
        want = [-60.0 + _shape_exact(float(x), curve) * 57.0 for x in xs]
        assert list(ys) == pytest.approx(want, rel=1e-9, abs=1e-9)


# ---------------------------------------------------------------------------
# Review round 2, D4: the class docstring says a 0-d array passed in is stored
# as the number it holds. time_scale was stored as the caller's live array, so
# a later write changed env.time_scale and str(env) while total_time and
# at_time kept the old scale.
# ---------------------------------------------------------------------------

class TestD4ZeroDTimeScaleIsNotKeptLive:

    def test_writing_into_a_0d_time_scale_changes_nothing(self):
        s = np.array(1.0)
        env = Envelope([0, 1, 0], times=[1, 1], time_scale=s)
        env.at_time(0.5)
        s[()] = 3.0
        assert env.time_scale == 1.0
        assert not isinstance(env.time_scale, np.ndarray)
        assert env.total_time == 2.0
        assert env.breakpoint_times == [0.0, 1.0, 2.0]
        assert str(env) == "Envelope(values=[0, 1, 0], times=1.0, curve=0.0)"
        # Hand: 1 s up, 1 s down; at 1.5 s the line is halfway down.
        assert env.at_time(1.5) == pytest.approx(0.5)

    def test_a_0d_time_scale_scales_like_the_number_it_holds(self):
        env = Envelope([0, 1, 0], times=[1, 1], time_scale=np.array(2.0))
        assert env.total_time == 4.0
        assert env.at_time(1.0) == pytest.approx(0.5)
