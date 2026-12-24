"""``approach`` swaps only a dominant for its tritone substitute.

A dominant is a V with a major third and, if it has one, a minor seventh:
``V``, ``V7``, ``V9``. ``Vmaj7``, ``v7``, ``ii7`` and ``viio7`` are not.
"""
import random

import pytest

from klotho.tonos import Key
from klotho.tonos.tonality import approach


@pytest.mark.parametrize("last", ['ii7', 'vi7', 'viio7', 'v7', 'Vmaj7', 'IV', 'bV7', 'bII7', 'VI', 'VII'])
def test_a_chord_that_is_not_a_dominant_is_kept(last):
    assert approach(['vi'], 1.0, with_=('V7', last), tritone=1.0, rng=1) == [
        'V7/vi', f'{last}/vi', 'vi']


@pytest.mark.parametrize("last", ['V', 'V7', 'V9'])
def test_a_dominant_is_swapped(last):
    assert approach(['vi7'], 1.0, with_=('ii7', last), tritone=1.0, rng=1) == [
        'ii7/vi', 'bII7/vi', 'vi7']


def test_an_applied_dominant_is_swapped_in_its_own_key():
    # V7/V before I in C is D7; its tritone substitute is Ab7, which is
    # bII7 of V. bII7 of I (Db7) is another chord.
    assert approach(['I'], 1.0, with_=('V7/V',), tritone=1.0, rng=1) == ['bII7/V/I', 'I']
    key = Key('C4')
    root = key['bII7/V/I'].reference_pitch
    assert abs(root.cents_difference(key['V7/V/I'].reference_pitch)) % 1200 == pytest.approx(600, abs=30)


def test_a_symbol_that_is_not_a_numeral_is_kept():
    assert approach(['I'], 1.0, with_=('X',), tritone=1.0, rng=1) == ['X/I', 'I']


def test_a_single_approach_chord_may_be_a_bare_string():
    assert approach(['I'], 1.0, with_='V7', rng=1) == ['V7/I', 'I']
    assert approach(['I'], 1.0, with_=(), tritone=1.0, rng=1) == ['I']


def test_the_default_call_draws_as_before():
    # One draw per symbol, and one more per approached symbol for the tritone.
    word = ['I', 'vi', 'ii', 'V7'] * 5
    rng, expected = random.Random(7), []
    for symbol in word:
        if rng.random() < 0.6:
            sub = rng.random() < 0.5
            target = symbol.replace('7', '')
            expected += [f'ii7/{target}', f"{'bII7' if sub else 'V7'}/{target}"]
        expected.append(symbol)
    assert approach(word, 0.6, tritone=0.5, rng=7) == expected


@pytest.mark.parametrize('dominant', ['V', 'V7', 'V9', 'V+', 'V+7', 'V7#5', 'Valt', 'Vsus4'])
def test_every_kind_of_dominant_is_swapped(dominant):
    assert approach(['I'], 1.0, with_=(dominant,), tritone=1.0, rng=1) == ['bII7/I', 'I']


@pytest.mark.parametrize('other', ['Vmaj7', 'VM7', 'Vm7', 'Vdim', 'Vo7', 'Vø7', 'v7', 'bV7', 'IV7',
                                   'V+maj7', 'V+M7', 'V-7', 'VΔ7', 'V^7', 'Vh7'])
def test_a_chord_on_the_fifth_degree_that_is_no_dominant_is_kept(other):
    assert approach(['I'], 1.0, with_=(other,), tritone=1.0, rng=1) == [f'{other}/I', 'I']
