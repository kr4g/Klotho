"""What a CompositionalUnit accepts for its instrument and fields when it is
built means the same as setting them afterwards.

Docket: RT-17, AF2-5 (a list of mfields; the caller's dict changed), SWX-8 (a
Pattern of instruments), AUD-50 (a Chord as an mfield value).
"""

import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.parameters.bind import Bind
from klotho.tonos import Chord
from klotho.topos import Pattern


def _p(uc, key):
    return [e.pfields.get(key) for e in uc]


def _m(uc, key):
    return [e.mfields.get(key) for e in uc]


@pytest.mark.parametrize('names', [['seat'], ('seat',), {'seat'}, ['group', 'seat'][1:]])
def test_mfields_can_be_a_list_of_names(names):
    uc = UC(prolatio=(1, 1), mfields=names)
    assert _m(uc, 'seat') == ['', ''] and _m(uc, 'group') == ['default'] * 2


def test_mfields_naming_group_keeps_the_empty_group_it_asked_for():
    assert _m(UC(prolatio=(1,), mfields=['group']), 'group') == ['']


def test_the_callers_dict_is_left_alone():
    fields = {'seat': 3}
    UC(prolatio=(1,), mfields=fields)
    assert fields == {'seat': 3}


@pytest.mark.parametrize('recipe, values', [
    (lambda: Pattern([1, 2]), [1, 2, 1]),
    (lambda: (lambda c: c.index / 10), [0, 0.1, 0.2]),
    (lambda: iter([7, 8, 9]).__next__, [7, 8, 9]),
])
def test_a_recipe_gives_one_value_per_note(recipe, values):
    built = UC(prolatio=(1, 1, 1), pfields={'amp': recipe(), 'pan': 0.5})
    assert _p(built, 'amp') == values and _p(built, 'pan') == [0.5] * 3
    after = UC(prolatio=(1, 1, 1))
    after.leaves.set_pfields(amp=recipe())
    assert _p(after, 'amp') == values
    assert _m(UC(prolatio=(1, 1, 1), mfields={'seat': recipe()}), 'seat') == values


def test_a_recipe_skips_rests():
    uc = UC(prolatio=(1, -1, 1), pfields={'amp': Pattern([1, 2])})
    assert [a for a, e in zip(_p(uc, 'amp'), uc) if not e.is_rest] == [1, 2]


def test_a_note_added_later_is_not_silenced_by_a_placeholder():
    uc = UC(prolatio=(1, 1), pfields={'amp': Pattern([0.3, 0.4])})
    uc._rt.insert_child(uc._rt.root, 2, proportion=1)
    assert _p(uc, 'amp') == [0.3, 0.4, None]


def test_a_pattern_or_function_of_instruments_gives_one_per_note():
    names = ['kl_tri', 'kl_saw']
    assert list(UC(prolatio=(1, 1, 1), inst=Pattern(names)).events['instrument']) == [
        'kl_tri', 'kl_saw', 'kl_tri']
    assert list(UC(prolatio=(1, 1, 1), inst=lambda c: names[c.index % 2]).events['instrument']) == [
        'kl_tri', 'kl_saw', 'kl_tri']
    assert list(UC(prolatio=(1, 1), inst='kl_saw').events['instrument']) == ['kl_saw'] * 2


def test_a_bind_stays_a_rule_at_the_root():
    uc = UC(prolatio=(1, 1), pfields={'amp': Bind(lambda: 0.5)})
    assert isinstance(uc._rt[uc._rt.root]['amp'], Bind) and _p(uc, 'amp') == [0.5, 0.5]


def test_a_pitch_name_is_checked_when_the_unit_is_built():
    uc = UC(prolatio=(1,), pfields={'freq': 'A4'})
    after = UC(prolatio=(1,))
    after.set_pfields(after._rt.root, freq='A4')
    assert type(uc._rt[uc._rt.root]['freq']) is type(after._rt[after._rt.root]['freq'])
    with pytest.raises(ValueError):
        UC(prolatio=(1,), pfields={'freq': 'H9x'})


def test_a_chord_is_a_value_in_a_meta_field():
    chord = Chord(['1/1', '5/4', '3/2'])
    uc = UC(prolatio=(1, 1), mfields={'chord': chord})
    assert _m(uc, 'chord') == [chord, chord]
    other = UC(prolatio=(1, 1))
    other.set_mfields(other._rt.root, chord=chord)
    other.leaves.set_mfields(seat=lambda c: c.index)
    assert _m(other, 'chord') == [chord, chord] and _m(other, 'seat') == [0, 1]
