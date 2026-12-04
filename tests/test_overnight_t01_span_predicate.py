"""T01 / F5a -- one span rule for RhythmTree and TemporalUnit.

Docket rows: SPAN-1, SPAN-2 (= NEW-37), SPAN-3, AUD-81 (duplicate of SPAN-2),
AUD-95, AUD-96. Governing ruling: ON-5, PROVISIONAL (overnight agent ruling,
awaiting Ryan), ``projects/overnight-2026-12-03/RULINGS.md``.

ON-5 states the rule, and every expected value below comes from it or from a
hand calculation -- never from running the code under test:

1. A ``bool`` is refused (a type confusion, AUD-96).
2. Any ``numbers.Integral`` -- numpy integers included -- is accepted if
   positive, and stored as a Python ``int``.
3. A positive ``Fraction`` is accepted and stored exact.
4. Every float is refused, whole-valued or not (``2.0``, ``0.5``,
   ``np.float64(2.0)``); so are ``Decimal``, ``str`` and every other type.
5. A non-positive value is checked before its type, so it never receives
   ``int()`` advice.

The SAME predicate decides at both doors, so each door is tested against the
rule separately: a test that only asserted "the two doors agree" would pass if
both were wrong the same way.

What the unfixed code did (measured 2026-12-03 at 903237f, for the record --
the expectations do not come from these numbers):

- ``RhythmTree(span=-1, meas='4/4', subdivisions=(1, 1)).durations`` was
  ``(-1/2, -1/2)``: every sound turned into a rest (SPAN-1).
- ``RhythmTree(span=0.5, ...)`` returned float durations ``(0.25, 0.25)``
  (SPAN-2 / AUD-81).
- ``TemporalUnit(span=2.0)`` was refused while ``RhythmTree(span=2.0)`` built
  (SPAN-3).
- ``TemporalUnit(span=True)`` built a one-bar unit (AUD-96).
- ``ut * np.int64(3)`` raised "unsupported operand type(s) for *: 'Chronon'
  and 'int'" (AUD-95).
"""

from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest

from klotho.chronos import RhythmTree, TemporalUnit
from klotho.thetos.composition.compositional import (
    CompositionalTree,
    CompositionalUnit,
)


def _rt(span):
    return RhythmTree(span=span, meas='4/4', subdivisions=(1, 1))


def _ut(span):
    return TemporalUnit(span=span, tempus='4/4', prolatio='d', bpm=60)


def _message(build, span):
    with pytest.raises(ValueError) as excinfo:
        build(span)
    return str(excinfo.value)


# ---------------------------------------------------------------------------
# The rule, value by value, at each door (SPAN-3: the doors must agree, so
# each is held to the ruling rather than to the other).
# ---------------------------------------------------------------------------

# Refused by ON-5. Each id says which clause refuses it.
REFUSED = [
    pytest.param(0, id='zero'),
    pytest.param(-1, id='negative-int'),
    pytest.param(-3, id='negative-int-3'),
    pytest.param(Fraction(-1, 2), id='negative-fraction'),
    pytest.param(np.int64(0), id='numpy-zero'),
    pytest.param(np.int64(-3), id='numpy-negative'),
    pytest.param(True, id='bool-true'),
    pytest.param(False, id='bool-false'),
    pytest.param(0.5, id='float-half'),
    pytest.param(2.0, id='float-whole'),
    pytest.param(np.float64(2.0), id='numpy-float-whole'),
    pytest.param(-0.5, id='float-negative'),
    pytest.param(Decimal(2), id='decimal'),
    pytest.param('2', id='str'),
]


@pytest.mark.parametrize('span', REFUSED)
def test_rhythmtree_refuses_what_the_rule_refuses(span):
    """SPAN-1 (non-positive), SPAN-2/AUD-81 (float), AUD-96 (bool), SPAN-3."""
    with pytest.raises(ValueError, match='span'):
        _rt(span)


@pytest.mark.parametrize('span', REFUSED)
def test_temporalunit_refuses_what_the_rule_refuses(span):
    with pytest.raises(ValueError, match='span'):
        _ut(span)


@pytest.mark.parametrize('span', REFUSED)
def test_compositionaltree_refuses_what_the_rule_refuses(span):
    """CompositionalTree inherits RhythmTree's constructor -- the same door."""
    with pytest.raises(ValueError, match='span'):
        CompositionalTree(span=span, meas='4/4', subdivisions=(1, 1))


@pytest.mark.parametrize('span', REFUSED)
def test_compositionalunit_refuses_what_the_rule_refuses(span):
    with pytest.raises(ValueError, match='span'):
        CompositionalUnit(span=span, tempus='4/4', prolatio='d', bpm=60)


@pytest.mark.parametrize('span', [-1, 0.5, True])
def test_from_ratios_reaches_the_same_door(span):
    with pytest.raises(ValueError, match='span'):
        RhythmTree.from_ratios(('1/4', '1/4'), span=span)


# ---------------------------------------------------------------------------
# What the rule accepts, with hand-derived results.
# ---------------------------------------------------------------------------

def test_a_numpy_integer_span_builds_a_two_bar_temporal_unit():
    """ON-5 clause 2, the replacement for the old numpy refusal.

    Hand-derived: two bars of 4/4 with the default beat 1/4 at 60 bpm are
    8 quarter notes at one second each, so 8.0 seconds.
    """
    assert _ut(np.int64(2)).duration == 8.0


def test_a_numpy_integer_span_is_stored_as_a_python_int_on_the_unit():
    assert type(_ut(np.int64(2)).span) is int


def test_a_numpy_integer_span_is_stored_as_a_python_int_on_the_tree():
    assert type(_rt(np.int64(2)).span) is int


def test_a_numpy_integer_span_builds_a_compositional_unit_too():
    uc = CompositionalUnit(span=np.int64(2), tempus='4/4', prolatio='d',
                           bpm=60)
    assert uc.duration == 8.0


def test_a_fraction_span_stays_exact_in_the_tree():
    """ON-5 clause 3 (green before and after: a guard against over-refusal).

    Hand-derived: half of a 4/4 bar is a half note (1/2 of a whole), and
    ``(1, 1)`` halves it again, so each leaf is a quarter -- 1/4.
    """
    rt = _rt(Fraction(1, 2))
    assert rt.durations == (Fraction(1, 4), Fraction(1, 4))
    assert all(type(d) is Fraction for d in rt.durations)
    assert rt.span == Fraction(1, 2)


def test_an_int_span_is_unchanged():
    """Green before and after. Two bars of 4/4 halved: one whole note each."""
    assert _rt(2).durations == (Fraction(1), Fraction(1))
    assert _ut(2).duration == 8.0


# ---------------------------------------------------------------------------
# AUD-96 -- a bool is a type confusion, at both doors, True AND False.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('build', [_rt, _ut], ids=['RhythmTree', 'TemporalUnit'])
@pytest.mark.parametrize('flag', [True, False])
def test_a_bool_span_is_refused_as_a_bool(build, flag):
    """``False`` used to be caught only because ``False <= 0``, and was told
    about zero and backwards spans. AUD-96: it is a type confusion, and the
    message names the type."""
    assert 'bool' in _message(build, flag)


# ---------------------------------------------------------------------------
# ON-5 clause 5 -- non-positive is checked first, and never gets int() advice.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('build', [_rt, _ut], ids=['RhythmTree', 'TemporalUnit'])
@pytest.mark.parametrize('span', [np.int64(0), np.int64(-3), 0, -3])
def test_a_non_positive_span_is_never_told_to_wrap_it_in_int(build, span):
    """``int(np.int64(0))`` is 0, which is refused again: the old advice to
    write ``span=int(...)`` cannot help a non-positive span."""
    assert 'span=int(' not in _message(build, span)


@pytest.mark.parametrize('build', [_rt, _ut], ids=['RhythmTree', 'TemporalUnit'])
def test_a_negative_float_takes_the_non_positive_branch(build):
    """Sign before type: a negative float must get exactly the explanation a
    negative int gets (modulo the value it quotes), not the float
    explanation. The two values are chosen so their reprs cannot occur in
    the prose by accident."""
    as_float = _message(build, -0.625).replace('-0.625', '<v>')
    as_int = _message(build, -7919).replace('-7919', '<v>')
    assert as_float == as_int


# ---------------------------------------------------------------------------
# Each door names its own parameters (the RT-30 precedent in ON-5).
# ---------------------------------------------------------------------------

def test_the_rhythmtree_float_refusal_speaks_rhythmtree():
    """A RhythmTree caller wrote ``meas``; there is no ``tempus`` here."""
    message = _message(_rt, 0.5)
    assert 'meas=' in message
    assert 'tempus' not in message


def test_the_temporalunit_float_refusal_speaks_temporalunit():
    """Pinned by tests/test_lane_b_ut_constructor_guards.py as well."""
    message = _message(_ut, 0.5)
    assert "tempus='2/4'" in message


def test_the_temporalunit_message_no_longer_claims_rhythmtree_skips_validation():
    """ON-5: the sentence "RhythmTree does NOT validate span" became false."""
    assert 'does NOT validate' not in _message(_ut, 0)


# ---------------------------------------------------------------------------
# AUD-95 -- a numpy integer factor meets the same crafted refusal as an int.
# ---------------------------------------------------------------------------

def _unit():
    return TemporalUnit(tempus='4/4', prolatio=(1, 1), bpm=60)


def test_ut_times_a_numpy_integer_gets_the_ambiguity_refusal():
    """The crafted message names both readings; ``repeat`` is the one only
    it carries."""
    with pytest.raises(TypeError) as excinfo:
        _unit() * np.int64(3)
    assert 'repeat' in str(excinfo.value)


def test_ut_times_a_numpy_integer_does_not_mention_chronon():
    with pytest.raises(TypeError) as excinfo:
        _unit() * np.int64(3)
    assert 'Chronon' not in str(excinfo.value)


def test_ut_divided_by_a_numpy_integer_halves_it_like_an_int():
    """AUD-95: ``__truediv__`` takes a bare int, so the numpy integer must
    agree. Hand-derived: 4/4 at beat 1/4, 60 bpm lasts 4.0 s; halved, the
    tempus is written 4/8 (numerator x 1, denominator x 2, raw ints) and lasts
    2.0 s."""
    half = _unit() / np.int64(2)
    assert (half.tempus.numerator, half.tempus.denominator) == (4, 8)
    assert half.duration == 2.0


def test_ut_times_a_bool_is_still_refused():
    """Green before and after: ``bool`` stays inside the int refusal, as the
    operator's comment says it does deliberately."""
    with pytest.raises(TypeError):
        _unit() * True
