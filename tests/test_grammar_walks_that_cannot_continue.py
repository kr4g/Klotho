"""markov_walk and Interpreter say why they stop, instead of a bare KeyError
or nothing at all."""
import random
from collections import defaultdict

import pytest

from klotho.topos.formal_grammars import Interpreter, balance_brackets, markov_walk


@pytest.mark.parametrize("table, start, state", [
    ({'C': {'G': 1}}, 'C', 'G'),               # G is reached and has no row
    ({'C': {'G': 1}, 'G': {}}, 'C', 'G'),      # G has an empty row
    ({'C': {'C': 1}}, 'F', 'F'),               # the start has no row
])
def test_a_state_with_no_way_on_is_named(table, start, state):
    with pytest.raises(ValueError) as info:
        markov_walk(table, start=start, length=5)
    msg = str(info.value)
    assert repr(state) in msg and 'transition' in msg and 'length' in msg


def test_a_walk_may_end_on_a_state_with_no_way_on():
    assert markov_walk({'C': {'G': 1}}, start='C', length=2) == ['C', 'G']


def test_a_table_that_answers_for_missing_states_is_asked():
    table = defaultdict(lambda: {'C': 1}, {'C': {'G': 1}})
    assert markov_walk(table, start='C', length=4) == ['C', 'G', 'C', 'G']


def test_the_length_is_the_number_of_states():
    table = {0: {0: 1}}
    for length in range(5):
        assert markov_walk(table, start=0, length=length) == [0] * length
        assert len(markov_walk(table, length=length)) == length
    assert markov_walk({}, length=0) == []


def test_a_walk_of_no_states_draws_nothing():
    rng = random.Random(3)
    before = rng.getstate()
    assert markov_walk({0: {0: 1}}, length=0, rng=rng) == []
    assert rng.getstate() == before


def test_a_negative_length_and_an_empty_table_are_refused():
    with pytest.raises(ValueError, match="length.*-1"):
        markov_walk({0: {0: 1}}, start=0, length=-1)
    with pytest.raises(ValueError, match="table"):
        markov_walk({}, length=3)


def test_none_can_be_a_state_that_is_reached():
    assert markov_walk({'a': {None: 1}, None: {'a': 1}}, start='a', length=3) == ['a', None, 'a']


def _depths(brackets=True):
    return Interpreter(actions={'p': lambda state, emit: emit(state.depth)}, brackets=brackets)


@pytest.mark.parametrize("word, position", [('p]p', 1), (']', 0), ('p[p]]p', 4), (['p', ']'], 1)])
def test_a_closing_bracket_with_no_opener_is_refused_with_its_place(word, position):
    with pytest.raises(ValueError) as info:
        _depths().run(word)
    msg = str(info.value)
    assert "']'" in msg and f'position {position}' in msg and 'balance_brackets' in msg


def test_the_remedy_works():
    assert _depths().run(balance_brackets('p[p]]p')) == [0, 1, 0]


def test_a_custom_pair_is_named_in_the_refusal():
    with pytest.raises(ValueError, match=r"'>'"):
        _depths(('<', '>')).run('p>')
    assert _depths(('<', '>')).run('p<p>]p') == [0, 1, 0]
    assert _depths(('<', '>')).run(balance_brackets('p>p', ('<', '>'))) == [0, 0]


def test_brackets_that_are_not_enabled_are_ordinary_symbols():
    assert _depths(None).run('p]p') == [0, 0]


def test_a_branch_left_open_still_runs():
    assert _depths().run('p[p') == [0, 1]
