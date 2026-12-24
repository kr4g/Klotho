"""What a CompositionalUnit accepts for its instrument and fields when it is
built means the same as setting them afterwards.

Docket: RT-17, AF2-5 (a list of mfields; the caller's dict changed), SWX-8 (a
Pattern of instruments), AUD-50 (a Chord as an mfield value).
"""

import random

import pytest

from klotho.chronos import TemporalBlock as BT, TemporalUnit as UT
from klotho.thetos import CompositionalUnit as UC, Ensemble
from klotho.thetos.parameters.bind import Bind
from klotho.tonos import Chord
from klotho.topos import Pattern
from klotho.topos.graphs.trees import Tree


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


# --- recipes given together, and by every route ---------------------------------

def _recipes(rng):
    return dict(inst=Pattern(['kl_tri', 'kl_saw']),
                mfields={'seat': lambda c: rng.randint(0, 99)},
                pfields={'amp': lambda c: rng.random(), 'pan': lambda c: c.mfields.get('seat')})


def test_recipes_together_mean_what_set_means():
    built = UC(prolatio=(1, 1, 1), **_recipes(random.Random(5)))
    after = UC(prolatio=(1, 1, 1))
    later = _recipes(random.Random(5))
    after.leaves.set(inst=later['inst'], pfields=later['pfields'], mfields=later['mfields'])
    for key in ('amp', 'pan'):
        assert _p(built, key) == _p(after, key)
    assert _m(built, 'seat') == _m(after, 'seat') == _p(built, 'pan')
    assert list(built.events['instrument']) == list(after.events['instrument'])


def test_a_recipe_can_read_when_its_note_sounds_in_a_placed_unit():
    block = BT([UT(tempus='8/4', bpm=60), UT(tempus='4/4', prolatio=(1, 1), bpm=60)],
               axis=1, sort_rows=False)
    uc = UC.from_ut(block[1], pfields={'amp': lambda c: c.real_onset, 'pan': 0.25})
    assert _p(uc, 'amp') == [4.0, 6.0] and _p(uc, 'pan') == [0.25] * 2


def test_a_recipe_can_read_what_the_tree_brought():
    tree = Tree(1, (1, 1, 1))
    for node, chord in zip(tree.leaf_nodes, 'ABC'):
        tree.set_node_data(node, chord=chord)
    uc = UC.from_tree(tree, pfields={'amp': lambda c: c.mfields.get('chord'), 'pan': 0.5})
    assert _p(uc, 'amp') == ['A', 'B', 'C'] and _p(uc, 'pan') == [0.5] * 3


@pytest.mark.parametrize('per_note', [False, True])
def test_a_group_given_by_name_outranks_the_family_of_the_instrument(per_note):
    ens = Ensemble(families={'a': ['kl_tri']})
    one = ens.family['a']['kl_tri']
    assert _m(UC(prolatio=(1, 1), inst=one), 'group') == ['a', 'a']
    uc = UC(prolatio=(1, 1), inst=Pattern([one]) if per_note else one, mfields={'group': 'solo'})
    assert _m(uc, 'group') == ['solo', 'solo']


@pytest.mark.parametrize('name', ['pfields', 'mfields'])
@pytest.mark.parametrize('nonsense', ['amp', 5])
def test_fields_that_are_neither_values_nor_names_are_refused_by_name(name, nonsense):
    with pytest.raises(TypeError, match=f'{name} must be a dict of values or a list of names'):
        UC(prolatio=(1,), **{name: nonsense})


def _tree_with_groups():
    tree = Tree(1, ((1, (1, 1)), 1))
    a, c = tree.successors(tree.root)
    tree.set_node_data(a, group='A')
    tree.set_node_data(c, group='C')
    return tree


@pytest.mark.parametrize('per_note', [False, True])
@pytest.mark.parametrize('kw', [{}, {'mfields': {'group': 'solo'}}], ids=['', 'and a default group'])
def test_the_groups_a_tree_brings_outrank_the_family_of_the_instrument(per_note, kw):
    one = Ensemble(families={'a': ['kl_tri']}).family['a']['kl_tri']
    uc = UC.from_tree(_tree_with_groups(), inst=Pattern([one]) if per_note else one, **kw)
    assert _m(uc, 'group') == ['A', 'A', 'C']


def test_naming_the_group_field_without_a_value_does_not_hide_the_family():
    one = Ensemble(families={'a': ['kl_tri']}).family['a']['kl_tri']
    assert _m(UC(prolatio=(1, 1), inst=one, mfields=['group']), 'group') == ['a', 'a']
