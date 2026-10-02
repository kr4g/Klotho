"""The travel scale and the shadow level cue on the binaural model.

Two additions to :meth:`SpeakerArray.binaural_coefficients`, both for
rendering a wide array onto headphones:

**travel** scales the part of every delay that comes from the speaker's
distance to the listener, and leaves the interaural part alone.  At
``travel=1.0`` the numbers are exactly what they were; at ``0.03`` a
24-speaker array that used to arrive over a 140 ms spread arrives over
4 ms, and a gesture that read as flams and echoes reads as movement.  The
decomposition, written out so the tests below can be derived by hand::

    d_c      distance from the speaker to the head centre
    d_min    the nearest speaker's d_c
    d_ear    distance from the speaker to one ear
    base     d_min / c                       (the same for every speaker)
    travel   (d_c - d_min) / c               (0 for the nearest speaker)
    residual (d_ear - d_c) / c               (the interaural part, signed)

    delay_ear(s) = base + s * travel + residual

so ``delay_l - delay_r`` (the ITD) does not depend on ``s`` at all, and the
difference between two SPEAKERS' arrivals scales with ``s``.

**shadow_ild_db** is a level cue tied to the head shadow: the ear the head
shadows is attenuated by ``shadow_ild_db * a`` decibels, where ``a`` is the
same 0..1 shadow amount that drives the one-pole cutoff.  Pure inverse
distance gives a far speaker almost no level difference between the ears
(0.2 dB at 25 ft), so the cutoff carries the whole cue; ``-6`` dB restores
one.  Off (``0.0``) by default, so no existing coefficient moves.

Every expected number here is hand arithmetic from the geometry written in
the test, never a value read back from the implementation.
"""

import math

import numpy as np
import pytest

from klotho.thetos.spatial import (
    SHADOW_HI_HZ,
    SHADOW_ILD_DB,
    SHADOW_LO_HZ,
    TRAVEL_PRESETS,
    SpeakerArray,
    fold_to_stereo,
    resolve_travel,
)

C = 1125.0          # ft/s, the default for an array in feet
HALF = 0.29         # ft, half the interaural distance


@pytest.fixture
def pair():
    """Two speakers on the listener's right, one near and one far.

    Listener at the origin facing north: ears at x = -0.29 (left) and
    x = +0.29 (right).

        A at (10, 0):  d_c = 10,  d_l = 10.29,  d_r =  9.71
        B at (50, 0):  d_c = 50,  d_l = 50.29,  d_r = 49.71

    d_min = 10, so A's travel is 0 and B's is 40 / 1125 s.
    """
    return SpeakerArray.from_positions(
        {'A': (10.0, 0.0), 'B': (50.0, 0.0)}, name='PAIR')


LISTENER = (0.0, 0.0)


class TestTravelOneIsTheOldModel:
    """``travel=1.0`` must not move a single number: it is the default, and
    every existing fixture and golden was written against it."""

    def test_default_delays_are_the_plain_path_lengths(self, pair):
        c = pair.binaural_coefficients(LISTENER)
        a, b = c.labels.index('A'), c.labels.index('B')
        assert c.delay_l[a] == pytest.approx(10.29 / C, abs=1e-15)
        assert c.delay_r[a] == pytest.approx(9.71 / C, abs=1e-15)
        assert c.delay_l[b] == pytest.approx(50.29 / C, abs=1e-15)
        assert c.delay_r[b] == pytest.approx(49.71 / C, abs=1e-15)

    def test_explicit_travel_one_equals_the_default(self, pair):
        assert pair.binaural_coefficients(LISTENER, travel=1.0).flat() == \
            pair.binaural_coefficients(LISTENER).flat()

    def test_the_coefficients_record_the_scale(self, pair):
        c = pair.binaural_coefficients(LISTENER)
        assert c.travel == 1.0
        assert c.shadow_ild_db == 0.0

    def test_travel_delays_are_the_unscaled_distance_part(self, pair):
        """Per lane, ``(d_c - d_min) / c``: what a consumer holding a table
        at one scale needs to re-derive it at another."""
        c = pair.binaural_coefficients(LISTENER)
        a, b = c.labels.index('A'), c.labels.index('B')
        assert c.travel_delays[a] == 0.0
        assert c.travel_delays[b] == pytest.approx(40.0 / C, abs=1e-15)


class TestTheTravelScale:
    def test_three_percent_by_hand(self, pair):
        """B at travel 0.03: base 10 + 0.03 * 40 = 11.2 ft of common path,
        then the ear residuals +0.29 (left) and -0.29 (right)."""
        c = pair.binaural_coefficients(LISTENER, travel=0.03)
        a, b = c.labels.index('A'), c.labels.index('B')
        assert c.delay_l[b] == pytest.approx(11.49 / C, abs=1e-15)
        assert c.delay_r[b] == pytest.approx(10.91 / C, abs=1e-15)
        # The nearest speaker has no travel to scale: unchanged.
        assert c.delay_l[a] == pytest.approx(10.29 / C, abs=1e-15)
        assert c.delay_r[a] == pytest.approx(9.71 / C, abs=1e-15)
        assert c.travel == 0.03

    def test_zero_keeps_only_the_interaural_part(self, pair):
        c = pair.binaural_coefficients(LISTENER, travel=0.0)
        b = c.labels.index('B')
        assert c.delay_l[b] == pytest.approx(10.29 / C, abs=1e-15)
        assert c.delay_r[b] == pytest.approx(9.71 / C, abs=1e-15)

    @pytest.mark.parametrize('s', [1.0, 0.10, 0.03, 0.0])
    def test_the_itd_does_not_depend_on_travel(self, pair, s):
        """``delay_l - delay_r`` is the ear residual difference, 0.58 ft
        for a speaker on the interaural axis, at every scale."""
        c = pair.binaural_coefficients(LISTENER, travel=s)
        for i in range(len(c)):
            assert c.delay_l[i] - c.delay_r[i] == \
                pytest.approx(0.58 / C, abs=1e-15)

    @pytest.mark.parametrize('s, feet', [(1.0, 40.0), (0.10, 4.0),
                                          (0.03, 1.2)])
    def test_the_inter_speaker_arrival_scales_with_travel(self, pair, s, feet):
        """B arrives ``s * 40 ft`` after A at either ear."""
        c = pair.binaural_coefficients(LISTENER, travel=s)
        a, b = c.labels.index('A'), c.labels.index('B')
        assert c.delay_r[b] - c.delay_r[a] == pytest.approx(feet / C,
                                                            abs=1e-15)
        assert c.delay_l[b] - c.delay_l[a] == pytest.approx(feet / C,
                                                            abs=1e-15)

    def test_travel_leaves_gains_and_shadow_alone(self, pair):
        full = pair.binaural_coefficients(LISTENER)
        close = pair.binaural_coefficients(LISTENER, travel=0.03)
        assert close.gain_l == full.gain_l and close.gain_r == full.gain_r
        assert close.shadow_l_hz == full.shadow_l_hz
        assert close.shadow_r_hz == full.shadow_r_hz
        assert close.travel_delays == full.travel_delays

    def test_sample_rate_quantizes_the_scaled_delay(self, pair):
        c = pair.binaural_coefficients(LISTENER, travel=0.03,
                                       sample_rate=48000)
        b = c.labels.index('B')
        assert c.delay_l[b] == int(round(11.49 / C * 48000))   # 490
        assert c.delay_r[b] == int(round(10.91 / C * 48000))   # 466

    def test_max_delay_is_checked_after_scaling(self, pair):
        """A far listener the full-scale decoder refuses is fine at 3 %."""
        far = (0.0, 0.0)
        wide = SpeakerArray.from_positions(
            {'A': (10.0, 0.0), 'B': (500.0, 0.0)}, name='WIDE')
        with pytest.raises(ValueError, match='delay line'):
            wide.binaural_coefficients(far, max_delay=0.33)
        c = wide.binaural_coefficients(far, max_delay=0.33, travel=0.03)
        assert c.max_delay() < 0.33

    def test_a_listener_closer_than_half_a_head_still_gets_no_negative_delay(self):
        """At travel 0 a speaker's residual can be more negative than the
        base when the head centre is within ``head_half`` of it.  The base
        is lifted so the smallest delay is exactly zero, never negative."""
        arr = SpeakerArray.from_positions(
            {'A': (0.2, 0.0), 'B': (40.0, 0.0)}, name='CLOSE')
        c = arr.binaural_coefficients((0.0, 0.0), travel=0.0)
        assert min(min(c.delay_l), min(c.delay_r)) == 0.0
        assert all(d >= 0.0 for d in c.delay_l + c.delay_r)


class TestTravelPresets:
    def test_the_three_presets(self):
        assert TRAVEL_PRESETS == {'full': 1.0, 'compact': 0.10, 'close': 0.03}

    @pytest.mark.parametrize('name, value', sorted(TRAVEL_PRESETS.items()))
    def test_a_preset_name_resolves(self, name, value):
        assert resolve_travel(name) == value

    def test_a_preset_name_works_on_the_array(self, pair):
        assert pair.binaural_coefficients(LISTENER, travel='close').flat() == \
            pair.binaural_coefficients(LISTENER, travel=0.03).flat()

    @pytest.mark.parametrize('bad', [-0.1, 1.5, float('nan'), float('inf')])
    def test_out_of_range_is_refused(self, pair, bad):
        with pytest.raises(ValueError, match='travel'):
            pair.binaural_coefficients(LISTENER, travel=bad)

    @pytest.mark.parametrize('bad', ['far', None, [0.5], True])
    def test_a_non_number_is_refused_naming_the_presets(self, bad):
        with pytest.raises((ValueError, TypeError), match='close'):
            resolve_travel(bad)


class TestTheShadowLevelCue:
    def test_off_by_default(self, pair):
        """Pure inverse distance, as before: 9.71 / 10.29 at the far ear."""
        c = pair.binaural_coefficients(LISTENER)
        a = c.labels.index('A')
        assert c.gain_r[a] == 1.0
        assert c.gain_l[a] == pytest.approx(9.71 / 10.29, abs=1e-12)

    def test_full_shadow_takes_the_whole_cue(self, pair):
        """A on the interaural axis: the left ear's extra path is one head
        width, so a_l = 1 and the left gain is scaled by -6 dB."""
        c = pair.binaural_coefficients(LISTENER, shadow_ild_db=-6.0)
        a = c.labels.index('A')
        assert c.gain_r[a] == 1.0
        assert c.gain_l[a] == pytest.approx(
            (9.71 / 10.29) * 10 ** (-6.0 / 20.0), abs=1e-12)
        assert c.shadow_ild_db == -6.0

    def test_a_partial_shadow_takes_a_proportional_cue(self):
        """A speaker at 45 degrees: a_l = (d_l - d_r) / (2 * 0.29)."""
        arr = SpeakerArray.from_positions({'D': (10.0, 10.0)}, name='DIAG')
        d_l = math.hypot(10.0 + HALF, 10.0)
        d_r = math.hypot(10.0 - HALF, 10.0)
        a_l = (d_l - d_r) / (2 * HALF)
        assert 0.0 < a_l < 1.0
        c = arr.binaural_coefficients((0.0, 0.0), shadow_ild_db=-6.0)
        assert c.gain_l[0] == pytest.approx(
            (d_r / d_l) * 10 ** (-6.0 * a_l / 20.0), abs=1e-12)
        assert c.gain_r[0] == 1.0
        # The cutoff is the same partial shadow, untouched by the cue.
        assert c.shadow_l_hz[0] == pytest.approx(
            SHADOW_HI_HZ + (SHADOW_LO_HZ - SHADOW_HI_HZ) * a_l, abs=1e-9)

    def test_a_speaker_dead_ahead_takes_no_cue(self):
        arr = SpeakerArray.from_positions({'C': (0.0, 10.0)}, name='C')
        c = arr.binaural_coefficients((0.0, 0.0), shadow_ild_db=-6.0)
        assert c.gain_l[0] == c.gain_r[0] == 1.0

    def test_the_documented_value(self):
        assert SHADOW_ILD_DB == -6.0

    def test_the_cue_keeps_gains_inside_the_decoder_range(self, pair):
        """``check_coefficients`` refuses a gain outside 0..1; the cue only
        ever attenuates."""
        from klotho.utils.playback.supersonic.spatial_defs import (
            check_coefficients,
        )
        c = pair.binaural_coefficients(LISTENER, shadow_ild_db=-6.0,
                                       travel=0.03)
        check_coefficients(c.flat(), len(c))

    @pytest.mark.parametrize('bad', [0.5, 6.0, float('nan')])
    def test_a_boost_is_refused(self, pair, bad):
        with pytest.raises(ValueError, match='shadow_ild_db'):
            pair.binaural_coefficients(LISTENER, shadow_ild_db=bad)


class TestTheOfflineFoldTakesTheSameParameters:
    """``fold_to_stereo`` is the second consumer of the coefficients; it
    has to agree with the live decoder about travel and the cue."""

    def _impulses(self, n_lanes, at, frames=4800):
        x = np.zeros((frames, n_lanes))
        for lane in range(n_lanes):
            x[at, lane] = 1.0
        return x

    def test_travel_moves_the_far_speaker_by_the_predicted_samples(self, pair):
        """Right ear: A arrives at round(9.71/1125 * 48000) = 414 samples,
        B at round(49.71/1125 * 48000) = 2121 at full travel and
        round(10.91/1125 * 48000) = 465.49 -> 465 at 3 %.  Each lane alone, so the
        argmax of the ear is that lane's arrival (a one-pole impulse
        response peaks on its first sample)."""
        a_only = self._impulses(2, 0)
        a_only[:, 1] = 0.0
        b_only = self._impulses(2, 0)
        b_only[:, 0] = 0.0
        ear_r = 1
        full_a = fold_to_stereo(a_only, pair, LISTENER)[:, ear_r]
        full_b = fold_to_stereo(b_only, pair, LISTENER)[:, ear_r]
        close_b = fold_to_stereo(b_only, pair, LISTENER, travel=0.03)[:, ear_r]
        assert int(np.argmax(full_a)) == 414
        assert int(np.argmax(full_b)) == 2121
        assert int(np.argmax(close_b)) == 465

    def test_the_cue_attenuates_the_shadowed_ear(self, pair):
        a_only = self._impulses(2, 0)
        a_only[:, 1] = 0.0
        plain = fold_to_stereo(a_only, pair, LISTENER)
        cued = fold_to_stereo(a_only, pair, LISTENER, shadow_ild_db=-6.0)
        # Right ear (near, unshadowed): identical.
        assert np.array_equal(plain[:, 1], cued[:, 1])
        # Left ear: scaled by exactly -6 dB, sample for sample.
        assert np.allclose(cued[:, 0], plain[:, 0] * 10 ** (-6.0 / 20.0),
                           atol=1e-15)

    def test_a_preset_name_is_accepted(self, pair):
        b_only = self._impulses(2, 0)
        b_only[:, 0] = 0.0
        assert np.array_equal(
            fold_to_stereo(b_only, pair, LISTENER, travel='close'),
            fold_to_stereo(b_only, pair, LISTENER, travel=0.03))
