"""Overnight T02 -- TemporalUnit argument refusals (docket AUD-89, AUD-97, AUD-82).

Every expected value below comes from the docket rows or from the documented
contract, never from running the code under test:

* AUD-89 -- ``sparsify``'s docstring says the probability is "0--1". A value
  outside that range (37.5, meant as a percentage; -0.5; NaN) is a mistake, and
  the old code answered it with total silence or with nothing at all. The fix
  refuses it before any leaf is touched. 0 and 1 stay legal: 0 rests nothing,
  1 rests every eligible leaf (uniform draws lie in [0, 1)).
* AUD-97 -- ``repeat(n)`` is "n copies". A negative count has no reading, and the
  old code returned an empty sequence. ``append``/``extend``'s ``repeat=`` did the
  same. Zero copies is a real request and stays an empty result, on purpose.
* AUD-82 -- the ``ut * int`` refusal message must recommend only spellings that
  Klotho accepts. For 0 and negatives the scaling reading (``ut * Fraction(k)``)
  is refused, and a negative ``repeat`` is refused after AUD-97.
"""

import math
import re
from fractions import Fraction

import pytest

from klotho.chronos import TemporalUnit as UT, TemporalUnitSequence as UTS
from klotho.thetos import CompositionalUnit as UC


def _ut():
    return UT(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)


def _rests(unit):
    return [c.is_rest for c in unit]


# --------------------------------------------------------------------------- #
# AUD-89 -- sparsify's probability is a fraction from 0 to 1
# --------------------------------------------------------------------------- #

class TestSparsifyProbabilityRange:

    def test_a_percentage_is_refused(self):
        with pytest.raises(ValueError):
            _ut().sparsify(37.5, seed=1)

    def test_the_percentage_refusal_names_the_fraction_to_pass(self):
        with pytest.raises(ValueError) as exc:
            _ut().sparsify(37.5, seed=1)
        assert '0.375' in str(exc.value)

    def test_a_refused_percentage_leaves_every_leaf_sounding(self):
        ut = _ut()
        with pytest.raises(ValueError):
            ut.sparsify(37.5, seed=1)
        assert _rests(ut) == [False, False, False, False]

    def test_a_negative_probability_is_refused(self):
        with pytest.raises(ValueError):
            _ut().sparsify(-0.5, seed=1)

    def test_nan_is_refused(self):
        with pytest.raises(ValueError):
            _ut().sparsify(math.nan, seed=1)

    def test_the_selector_door_is_refused_too(self):
        with pytest.raises(ValueError):
            _ut().leaves.sparsify(37.5, 1)

    def test_the_node_handle_door_is_refused_too(self):
        handle = _ut().leaves[0]                    # a UTNodeHandle
        with pytest.raises(ValueError):
            handle.sparsify(37.5, seed=1)

    def test_the_compositional_unit_door_is_refused_too(self):
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
        with pytest.raises(ValueError):
            uc.sparsify(37.5, seed=1)

    # Guards against an over-eager fix: both ends of [0, 1] are legal.
    def test_zero_rests_nothing(self):
        ut = _ut()
        ut.sparsify(0, seed=1)
        assert _rests(ut) == [False, False, False, False]

    def test_one_rests_every_leaf(self):
        ut = _ut()
        ut.sparsify(1, seed=1)
        assert _rests(ut) == [True, True, True, True]

    def test_a_callable_probability_on_a_compositional_unit_is_untouched(self):
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
        uc.sparsify(lambda ctx: True)
        assert _rests(uc) == [True, True, True, True]

    # Review round 1: the percentage hint must not misfire on a float that
    # overshoots 1. In IEEE doubles (0.1 + 0.2) / 0.3 is 1.0000000000000002; a
    # caller who computed it meant 1 (rest every leaf). Reading it as 1 percent
    # and advising 0.01 rests nothing -- the AUD-82 shape again, a recommended
    # spelling that does the opposite of what the caller wanted.
    def test_a_float_overshoot_of_one_is_not_read_as_a_percentage(self):
        p = (0.1 + 0.2) / 0.3
        assert p > 1                                # the premise (IEEE doubles)
        with pytest.raises(ValueError) as exc:
            _ut().sparsify(p, seed=1)
        msg = str(exc.value)
        assert 'percentage' not in msg
        assert 'pass 0.01' not in msg

    def test_the_overshoot_refusal_points_back_to_one(self):
        p = (0.1 + 0.2) / 0.3
        with pytest.raises(ValueError) as exc:
            _ut().sparsify(p, seed=1)
        assert 'min(p, 1)' in str(exc.value)
        ut = _ut()
        ut.sparsify(min(p, 1), seed=1)              # following the advice
        assert _rests(ut) == [True, True, True, True]

    # 1.5 as "1.5 percent" is not a plausible request, so no percentage hint
    # (the old hint said "pass 0.015").
    @pytest.mark.parametrize('p', [1.5, 1.999])
    def test_a_value_between_one_and_two_gets_no_percentage_hint(self, p):
        with pytest.raises(ValueError) as exc:
            _ut().sparsify(p, seed=1)
        msg = str(exc.value)
        assert 'percentage' not in msg
        assert 'pass 0.0' not in msg

    # Guard: where the percentage reading is plausible the row's hint stays
    # ("37.5 looks like a percentage; pass 0.375"), including both ends.
    @pytest.mark.parametrize('p, fraction', [(2, '0.02'), (37.5, '0.375'),
                                             (100, '1')])
    def test_the_percentage_hint_still_fires_from_two_to_a_hundred(self, p,
                                                                   fraction):
        with pytest.raises(ValueError) as exc:
            _ut().sparsify(p, seed=1)
        msg = str(exc.value)
        assert 'looks like a percentage' in msg
        assert f'pass {fraction}.' in msg


# --------------------------------------------------------------------------- #
# AUD-97 -- a negative repeat count is refused; zero copies is an empty result
# --------------------------------------------------------------------------- #

class TestRepeatCount:

    def test_a_negative_repeat_is_refused_on_a_unit(self):
        with pytest.raises(ValueError):
            _ut().repeat(-2)

    def test_a_negative_repeat_is_refused_on_a_compositional_unit(self):
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
        with pytest.raises(ValueError):
            uc.repeat(-1)

    def test_a_negative_repeat_is_refused_on_a_sequence(self):
        with pytest.raises(ValueError):
            UTS([_ut(), _ut()]).repeat(-1)

    def test_append_refuses_a_negative_repeat(self):
        with pytest.raises(ValueError):
            UTS().append(_ut(), repeat=-1)

    def test_append_refusal_leaves_the_sequence_unchanged(self):
        seq = UTS([_ut()])
        with pytest.raises(ValueError):
            seq.append(_ut(), repeat=-1)
        assert len(seq) == 1

    def test_extend_refuses_a_negative_repeat(self):
        with pytest.raises(ValueError):
            UTS().extend([_ut(), _ut()], repeat=-3)

    def test_extend_refusal_does_not_consume_a_generator(self):
        units = [_ut(), _ut()]
        gen = (u for u in units)
        with pytest.raises(ValueError):
            UTS().extend(gen, repeat=-1)
        assert len(list(gen)) == 2

    # The decision AUD-97 asks for: zero copies is a real request, and its
    # answer is an empty sequence (Python's own `[x] * 0`, `range(0)`).
    def test_zero_copies_is_an_empty_sequence(self):
        out = _ut().repeat(0)
        assert isinstance(out, UTS)
        assert len(out) == 0

    def test_append_with_repeat_zero_appends_nothing(self):
        seq = UTS([_ut()])
        seq.append(_ut(), repeat=0)
        assert len(seq) == 1

    def test_a_positive_count_still_means_copies(self):
        assert len(_ut().repeat(3)) == 3


# --------------------------------------------------------------------------- #
# AUD-82 -- the ut * int message recommends only spellings Klotho accepts
# --------------------------------------------------------------------------- #

_SPELLING = re.compile(r"write (ut\.repeat\((-?\d+)\)|ut \* Fraction\((-?\d+)\))")


def _recommended(k):
    with pytest.raises(TypeError) as exc:
        _ut() * k
    return _SPELLING.findall(str(exc.value))


class TestIntRefusalMessage:

    @pytest.mark.parametrize('k', [0, -1, -3, 3])
    def test_every_spelling_the_message_recommends_is_accepted(self, k):
        for spelling, rep, frac in _recommended(k):
            ut = _ut()
            if rep:
                out = ut.repeat(int(rep))
                assert len(out) == int(rep)
            else:
                ut * Fraction(int(frac))     # must not raise

    def test_zero_still_offers_the_copies_reading(self):
        assert [s for s, _, _ in _recommended(0)] == ['ut.repeat(0)']

    def test_a_negative_int_is_still_refused_as_a_type_error(self):
        with pytest.raises(TypeError):
            _ut() * -1

    def test_a_positive_int_still_names_both_readings(self):
        assert sorted(s for s, _, _ in _recommended(3)) == [
            'ut * Fraction(3)', 'ut.repeat(3)']
