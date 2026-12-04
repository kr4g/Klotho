"""Overnight T26: four tonos defects (docket rows AUD-53, AUD-59, AUD-63, TONOS-11).

Every expected value below comes from the docket row, the function's own
docstring, or a hand calculation -- none from running the code under test.
"""
import signal
from contextlib import contextmanager
from fractions import Fraction

import pytest

from klotho.tonos import ToneLattice, first_equave, tonicize
from klotho.tonos.systems.harmonic_trees.spectrum import Spectrum


# ----------------------------------------------------------------------
# AUD-53: ToneLattice ratio 0 (or negative) hangs the interpreter.
# ----------------------------------------------------------------------
@contextmanager
def _deadline(seconds=3):
    """Turn a hang into a test failure (SIGALRM interrupts the pure-Python loop)."""
    def _boom(signum, frame):
        raise TimeoutError(f"still running after {seconds} s -- the reduction loop spins")
    old = signal.signal(signal.SIGALRM, _boom)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


@pytest.mark.parametrize("equave_reduce", [True, False])
@pytest.mark.parametrize("bad", [0, Fraction(0), -1, "-3/2"])
def test_aud53_lattice_lookup_refuses_non_positive_ratio(equave_reduce, bad):
    # equave_reduce=True reaches _custom_equave_reduce (bipolar default);
    # equave_reduce=False reaches _canonical_class through _match_key.
    tl = ToneLattice.from_generators((3, 5), resolution=2, equave_reduce=equave_reduce)
    with _deadline():
        with pytest.raises(ValueError, match="cannot reduce"):
            tl.get_coordinates_for_ratio(bad)


def test_aud53_non_bipolar_lattice_refuses_zero():
    tl = ToneLattice.from_generators((3, 5), resolution=2, equave_reduce=True, bipolar=False)
    with _deadline():
        with pytest.raises(ValueError, match="cannot reduce"):
            tl.get_coordinates_for_ratio(0)


def test_aud53_positive_lookup_unchanged():
    # Hand check: 3/2 is the first generator, coordinate (1, 0).
    tl = ToneLattice.from_generators((3, 5), resolution=2, equave_reduce=True)
    assert tl.get_coordinates_for_ratio("3/2") == (1, 0)


# ----------------------------------------------------------------------
# AUD-59: Spectrum.modulate subscripts a Pitch.
# ----------------------------------------------------------------------
def test_aud59_modulate_aligns_source_partial_with_target_partial():
    a = Spectrum(100.0, [1, 2, 3, 4])
    b = Spectrum(150.0, [1, 2, 3, 4])
    # Hand calculation: a's partial 2 is 200 Hz, b's partial 3 is 450 Hz.
    # Ratio 450/200 = 2.25, so the new fundamental is 100 * 2.25 = 225 Hz,
    # and the new spectrum's partial 2 sits at 450 Hz, on b's partial 3.
    m = a.modulate(b, source_partial=2, target_partial=3)
    assert m.fundamental.freq == pytest.approx(225.0, rel=1e-9)
    assert m.partials == a.partials
    assert m.freq[1] == pytest.approx(450.0, rel=1e-9)


# ----------------------------------------------------------------------
# AUD-63: first_equave is one register too high for non-power harmonics.
# The docstring: "harmonics 2 and 3 first appear in equave 1 (range 2--4),
# harmonic 5 first appears in equave 2 (range 4--8)". So register n is the
# half-open range [equave**n, equave**(n+1)), exact powers at its bottom.
# ----------------------------------------------------------------------
def test_aud63_docstring_harmonic_3_is_equave_1():
    assert first_equave(3) == 1


def test_aud63_docstring_harmonic_5_is_equave_2():
    assert first_equave(5) == 2


@pytest.mark.parametrize("harmonic,expected", [
    (1, 0), (2, 1), (4, 2), (7, 2), (8, 3), (15, 3), (16, 4),
])
def test_aud63_register_ranges_octave(harmonic, expected):
    assert first_equave(harmonic) == expected


@pytest.mark.parametrize("harmonic,expected", [
    (1, 0), (2, 0), (3, 1), (8, 1), (9, 2), (26, 2), (27, 3),
])
def test_aud63_register_ranges_tritave(harmonic, expected):
    # equave 3: register 0 = [1, 3), 1 = [3, 9), 2 = [9, 27), 3 = [27, 81)
    assert first_equave(harmonic, equave=3) == expected


def test_aud63_max_equave_bound():
    # harmonic 9 lives in register 3 ([8, 16)); a search capped at 2 finds nothing.
    assert first_equave(9, max_equave=2) is None
    assert first_equave(9, max_equave=3) == 3


@pytest.mark.parametrize("harmonic, equave", [
    (1, 1), (3, 1), (1, "1/2"), (Fraction(3, 4), "1/2"), (1, 0), (2, -2),
])
def test_aud63_degenerate_equave_is_refused_not_hung(harmonic, equave):
    # An equave of 1 or less has no registers: equave**(n+1) never rises past
    # the harmonic, so the search would never end. It must refuse, at once.
    with _deadline():
        with pytest.raises(ValueError, match="cannot reduce"):
            first_equave(harmonic, equave=equave)


# ----------------------------------------------------------------------
# TONOS-11: tonicize compares skip with the raw symbol.
# ----------------------------------------------------------------------
@pytest.mark.parametrize("tonic", ["Imaj7", "I7", "I6", "i7", "im7"])
def test_tonos11_tonic_with_quality_is_skipped(tonic):
    # Docstring: "Symbols never tonicized (default: the tonic)."
    out = tonicize([tonic], probability=1.0, rng=1)
    assert out == [tonic]


def test_tonos11_custom_skip_with_quality_matches_by_degree():
    # skip=('IV',) names the subdominant; IVmaj7 is the subdominant.
    out = tonicize(['IVmaj7', 'V7'], probability=1.0, skip=('IV',), rng=1)
    assert out == ['IVmaj7', 'V7/V', 'V7']


def test_tonos11_non_tonic_still_tonicized():
    out = tonicize(['Imaj7', 'vi7', 'ii7', 'V7'], probability=1.0, rng=1)
    assert out == ['Imaj7', 'V7/vi', 'vi7', 'V7/ii', 'ii7', 'V7/V', 'V7']


def test_tonos11_skipped_symbol_draws_no_randomness():
    # A skipped tonic must not consume a draw, so the rest of the word sees the
    # same stream it would see without the tonic. Independent reference: the
    # same seed over the word without its tonic.
    with_tonic = tonicize(['Imaj7', 'vi', 'ii', 'V7'], 0.5, rng=11)
    without = tonicize(['vi', 'ii', 'V7'], 0.5, rng=11)
    assert with_tonic == ['Imaj7'] + without


# Review round 1: a bare string is one skip entry, not a set of characters.
# ``skip=('IV')`` is the common 1-tuple slip and evaluates to ``'IV'``.
# Expected values are hand-derived: at probability 1 every symbol whose
# degree is not skipped is preceded by its V7.
@pytest.mark.parametrize('skip, expected', [
    ('IV', ['V7/I', 'I', 'V7/ii', 'ii', 'IV', 'V7/V', 'V7']),
    ('ii', ['V7/I', 'I', 'ii', 'V7/IV', 'IV', 'V7/V', 'V7']),
    ('V7', ['V7/I', 'I', 'V7/ii', 'ii', 'V7/IV', 'IV', 'V7']),
])
def test_tonos11_bare_string_skip_is_one_entry(skip, expected):
    assert tonicize(['I', 'ii', 'IV', 'V7'], 1.0, skip=skip, rng=1) == expected
