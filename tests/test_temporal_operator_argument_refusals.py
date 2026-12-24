"""fuse, convolve, decompose and unit scaling name the argument they refuse."""
from fractions import Fraction

import numpy as np
import pytest

from klotho.chronos import TemporalBlock, TemporalUnit, TemporalUnitSequence
from klotho.chronos.rhythm_trees import RhythmTree
from klotho.chronos.temporal_units.algorithms import (
    convolve, decompose, fuse, modulate_tempo,
)
from klotho.thetos import CompositionalUnit


def _ut(**kw):
    args = dict(tempus='4/4', prolatio=(1, (2, (1, 1)), 1), beat='1/4', bpm=60)
    args.update(kw)
    return TemporalUnit(**args)


def _tempi(seq):
    return [str(u.tempus) for u in seq.seq]


# ---------------------------------------------------------------- reference

MALFORMED = ['1/2', 120, (), ('1/2',), ('1/2', 120, 3), {},
             {0: '1/2', 1: 120}, np.array([1, 2]), 0, '']


@pytest.mark.parametrize('verb', [fuse, convolve])
@pytest.mark.parametrize('reference', MALFORMED, ids=repr)
def test_a_reference_that_is_not_a_pair_is_refused(verb, reference):
    with pytest.raises(TypeError, match=r'reference must be a 2-tuple') as e:
        verb(_ut(), _ut(), reference=reference)
    assert verb.__name__ in str(e.value)
    assert repr(reference) in str(e.value)


def test_fuse_does_not_send_its_caller_to_convolve():
    with pytest.raises(TypeError) as e:
        fuse(_ut(), _ut(), reference='1/2')
    assert 'convolve' not in str(e.value)


def test_a_malformed_reference_is_refused_inside_a_sequence_operand():
    with pytest.raises(TypeError, match='2-tuple'):
        fuse(TemporalUnitSequence([_ut()]), reference=5)


@pytest.mark.parametrize('verb', [fuse, convolve])
@pytest.mark.parametrize('reference, exc, word', [
    (('x', 60), ValueError, 'beat'),
    (('1/0', 60), ValueError, 'beat'),
    (('0', 60), ValueError, 'beat cannot be zero'),
    (('-1/4', 60), ValueError, 'beat must be positive'),
    ((None, 60), TypeError, 'beat'),
    (('1/2', 0), ValueError, 'bpm cannot be zero'),
    (('1/2', -3), ValueError, 'bpm must be positive'),
    (('1/2', float('nan')), ValueError, 'bpm'),
    (('1/2', None), TypeError, 'bpm'),
    (('1/2', True), TypeError, 'bpm'),
])
def test_a_reference_with_a_wrong_half_names_that_half(verb, reference, exc, word):
    with pytest.raises(exc, match=word):
        verb(_ut(), _ut(), reference=reference)


@pytest.mark.parametrize('reference', [
    ('1/2', 120), ['1/2', 120], (Fraction(1, 2), '120'), (0.5, np.int64(120)),
    ('1/2', np.float32(120)),
])
def test_every_spelling_of_one_reference_gives_one_result(reference):
    # 4 s of 4/4 at a quarter = 60 is 8 half notes at a half = 120, so two
    # bars fused are 16 halves = 32/4, and still 8 s.
    out = fuse(_ut(), _ut(), reference=reference)
    assert str(out.tempus) == '32/4'
    assert out.beat == Fraction(1, 2) and out.bpm == 120
    assert out.duration == pytest.approx(8.0)
    # Four quarters of 1 s are four 1/1 bars there; 1 2 3 4 3 2 1.
    assert _tempi(convolve(_ut(), _ut(), reference=reference)) == [
        '1/1', '2/1', '3/1', '4/1', '3/1', '2/1', '1/1']


def test_a_float32_tempo_is_read_as_written():
    # x at 60 re-expressed at 87.3: 4/4 * 873/600 = 3492/2400.
    out = modulate_tempo(_ut(prolatio='d'), '1/4', np.float32(87.3))
    assert out.tempus.to_fraction() == Fraction(873, 600)


def test_a_numpy_integer_tempo_and_beat_are_read_as_integers():
    # 4/4 at a quarter = 60 is 4 s: 8 quarters at 120, one whole at 15.
    out = modulate_tempo(_ut(prolatio='d'), '1/4', np.int64(120))
    assert str(out.tempus) == '8/4' and out.duration == pytest.approx(4.0)
    back = modulate_tempo(out, np.int64(1), np.int64(15))
    assert back.tempus.to_fraction() == 1
    assert back.duration == pytest.approx(4.0)


@pytest.mark.parametrize('beat, bpm, word', [
    ('x', 60, 'beat'), ('1/4', 0, 'bpm'), ('1/4', None, 'bpm'), (0, 60, 'beat')])
def test_modulate_tempo_names_the_half_it_refuses(beat, bpm, word):
    with pytest.raises((TypeError, ValueError), match=word):
        modulate_tempo(_ut(), beat, bpm)


# ------------------------------------------------------- operands of convolve

@pytest.mark.parametrize('wrong', [
    5, None, '1/2', (1, 2), [], RhythmTree(meas='4/4', subdivisions=(1, 1)),
    TemporalUnit, 0], ids=lambda v: getattr(v, '__name__', type(v).__name__))
def test_convolve_refuses_an_operand_of_a_wrong_kind_in_both_places(wrong):
    with pytest.raises(TypeError, match=r'convolve takes .*; h is '
                       + type(wrong).__name__):
        convolve(_ut(), wrong)
    with pytest.raises(TypeError, match=r'convolve takes .*; x is '
                       + type(wrong).__name__):
        convolve(wrong, _ut())


def test_convolve_refuses_a_block_also_inside_a_sequence():
    block = TemporalBlock([_ut(), _ut()])
    with pytest.raises(TypeError, match='x is TemporalBlock.*rows'):
        convolve(block, _ut())
    with pytest.raises(TypeError, match='a member of h is TemporalBlock'):
        convolve(_ut(), TemporalUnitSequence([_ut(), block]))


def test_convolve_sends_a_rhythm_tree_to_a_call_that_works():
    rt = RhythmTree(meas='4/4', subdivisions=(1, 1))
    with pytest.raises(TypeError, match='TemporalUnit.from_rt'):
        convolve(rt, _ut())
    assert _tempi(convolve(TemporalUnit.from_rt(rt), _ut(prolatio='d'))) == [
        '1/2', '1/2']


def test_convolve_still_takes_units_compositional_units_and_sequences():
    uc = CompositionalUnit(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=60)
    seq = TemporalUnitSequence([_ut(tempus='1/2', prolatio='d')] * 2)
    want = ['1/4', '1/2', '1/4']   # (1/2, 1/2) by itself
    assert _tempi(convolve(uc, uc)) == want
    assert _tempi(convolve(seq, uc)) == want
    with pytest.raises(ValueError, match='non-empty'):
        convolve(TemporalUnitSequence([]), uc)


# -------------------------------------------------------- depth of decompose

@pytest.mark.parametrize('integer', [int, np.int64, np.uint8, np.int32])
def test_depth_takes_every_integer(integer):
    assert _tempi(decompose(_ut(), depth=integer(1))) == ['1/4', '1/2', '1/4']
    assert _tempi(decompose(_ut(), depth=integer(0))) == ['4/4']


@pytest.mark.parametrize('depth', [
    True, np.True_, 1.0, np.float64(1), '1', -1, np.int64(-1), 3, np.int64(3),
    Fraction(1)], ids=repr)
def test_depth_refuses_what_is_no_depth(depth):
    with pytest.raises(ValueError, match=r'depth must be an int in \[0, 2\]'):
        decompose(_ut(), depth=depth)


# ---------------------------------------------------- string and float factors

@pytest.mark.parametrize('text', ['1/0', '3/0', '-1/0', '0/0'])
def test_a_factor_with_a_zero_denominator_is_refused_alike(text):
    for symbol, scale in (('*', lambda u: u * text), ('/', lambda u: u / text),
                          ('*', lambda u: text * u)):
        with pytest.raises(ZeroDivisionError) as e:
            scale(_ut())
        assert f'TemporalUnit {symbol} {text!r}' in str(e.value)
        assert 'divides by zero' in str(e.value)


def test_a_factor_that_is_no_fraction_is_refused_alike():
    for scale in (lambda u: u * 'x', lambda u: u / 'x'):
        with pytest.raises(TypeError, match="'x' does not parse"):
            scale(_ut())


def test_a_factor_that_parses_keeps_its_own_answer():
    assert str((_ut() * '3/2').tempus) == '12/8'
    assert str((_ut() / '3/2').tempus) == '8/12'
    with pytest.raises(ValueError, match='by zero'):
        _ut() * '0/1'
    with pytest.raises(ZeroDivisionError, match='division by zero'):
        _ut() / '0/1'


@pytest.mark.parametrize('value', [float('nan'), float('inf'), -float('inf')])
def test_a_factor_that_is_not_finite_is_refused(value):
    for scale in (lambda u: u * value, lambda u: u / value):
        with pytest.raises(ValueError, match='finite'):
            scale(_ut())


def test_the_remedy_for_a_zero_can_be_followed():
    from klotho.chronos import TemporalUnit
    from klotho.chronos.temporal_units.algorithms import fuse, modulate_tempo
    u = TemporalUnit(tempus='4/4', prolatio=(1, 1))
    for call, remedy in [
            (lambda: modulate_tempo(u, '1/4', 0), 'Give the beats per minute'),
            (lambda: modulate_tempo(u, 0, 60), 'Give the note value'),
            (lambda: fuse(u, u, reference=('1/4', 0)), 'Give both'),
            (lambda: fuse(u, u, reference=(0, 60)), 'Give both')]:
        with pytest.raises(ValueError, match=remedy) as said:
            call()
        assert 'Omit' not in str(said.value)
