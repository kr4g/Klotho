"""Wrong arguments at small doors of topos, chronos and tonos are answered
with the valid choices, and the public name lists are true."""
import importlib
from fractions import Fraction

import numpy as np
import pytest

from klotho.chronos import RhythmTree, TemporalUnit
from klotho.thetos import CompositionalUnit
from klotho.tonos import HarmonicTree, Pitch, cent, ratio
from klotho.tonos.systems.combination_product_sets import Hexany
from klotho.tonos.systems.tonnetz import Tonnetz
from klotho.topos.graphs import Graph, Tree
from klotho.types import frequency, midi


# ----------------------------------------------------------------- empty_graph

@pytest.mark.parametrize('count', [2 ** 80, 2 ** 32], ids=['2**80', '2**32'])
def test_more_nodes_than_a_graph_can_hold_are_refused(count):
    with pytest.raises(ValueError, match='n_nodes must be below'):
        Graph.empty_graph(count)


@pytest.mark.parametrize('count', [1.5, 2.0, '3', None, Fraction(2)], ids=repr)
def test_a_node_count_that_is_no_count_is_refused_by_name(count):
    with pytest.raises(TypeError, match='n_nodes must be a whole number'):
        Graph.empty_graph(count)


def test_a_node_count_still_works():
    assert Graph.empty_graph(0).number_of_nodes() == 0
    assert Graph.empty_graph(np.int64(3)).number_of_nodes() == 3
    assert Graph.empty_graph(2, labels=['a', 'b']).number_of_nodes() == 2
    with pytest.raises(ValueError, match='>= 0'):
        Graph.empty_graph(-1)


# ------------------------------------------------------------- Tonnetz moves

TRIANGLE = [(0, 0), (1, 0), (0, 1)]


@pytest.mark.parametrize('move, exc', [
    ('N', ValueError), ('H', ValueError), ('', ValueError), ('1/0', ValueError),
    (None, TypeError)])
def test_an_unknown_move_is_told_the_moves(move, exc):
    with pytest.raises(exc) as e:
        Tonnetz().flip(TRIANGLE, move)
    message = str(e.value)
    for word in (repr(move), "'P'", "'R'", "'L'", "'S'", '3/2', '5/4', '6/5'):
        assert word in message


def test_every_move_the_message_names_is_accepted():
    tonnetz = Tonnetz()
    for move in ('P', 'R', 'L', 'S', (1, 0), '3/2', '5/4', '6/5'):
        assert len(tonnetz.flip(TRIANGLE, move)) == 3


# ------------------------------------------------------------- Hexany.chord

def test_a_factor_given_as_a_node_is_told_how_to_find_the_node():
    hexany = Hexany((1, 3, 5, 7))
    with pytest.raises(KeyError) as e:
        hexany.chord([(1, 5), (1, 7)])
    message = str(e.value)
    assert 'node numbers' in message and "get_node_by('combo', (1, 7))" in message
    node = hexany.get_node_by('combo', (1, 7))
    assert [Fraction(d) for d in hexany.chord([node]).degrees] == [Fraction(7, 4)]
    for wrong in (6, -1, 'A'):
        with pytest.raises(KeyError, match='node numbers'):
            hexany.chord([wrong])


# ------------------------------------------------------------------ from_tree

@pytest.mark.parametrize('tree', [
    Tree('a', (1, 2, 3)), HarmonicTree(1, (2, 3))], ids=['Tree', 'HarmonicTree'])
def test_a_tree_without_a_bar_is_told_to_say_the_bar(tree):
    with pytest.raises(ValueError, match="metric_duration.*meas='4/4'") as e:
        RhythmTree.from_tree(tree)
    assert type(tree).__name__ in str(e.value)
    # the remedy works
    rt = RhythmTree(meas='4/4', subdivisions=tree.group.S)
    assert len(rt.durations) == len(tree.leaf_nodes)


@pytest.mark.parametrize('wrong', [None, 3, (1, 1)], ids=repr)
def test_from_tree_refuses_what_is_no_tree(wrong):
    with pytest.raises(TypeError, match='from_tree takes a Tree; got '
                       + type(wrong).__name__):
        RhythmTree.from_tree(wrong)


# ------------------------------------------------------------ Pitch.transpose

@pytest.mark.parametrize('interval, exc', [
    (frequency(440), TypeError), (midi(60), TypeError), (None, TypeError),
    ((3, 2), TypeError), ('x', ValueError), ('1/0', ValueError)],
    ids=['frequency', 'midi', 'None', 'tuple', 'x', '1/0'])
def test_transpose_names_the_kind_given_and_the_kinds_taken(interval, exc):
    with pytest.raises(exc) as e:
        Pitch('C4').transpose(interval)
    message = str(e.value)
    for word in ('transpose', type(interval).__name__, '3/2', 'ratio(1.5)',
                 'cent(700)'):
        assert word in message


def test_transpose_still_takes_every_kind_the_message_names():
    c = Pitch('C4')
    for interval in ('3/2', Fraction(3, 2), ratio(1.5)):
        assert c.transpose(interval).freq == pytest.approx(c.freq * 1.5)
    assert c.transpose(2).freq == pytest.approx(c.freq * 2)
    assert c.transpose(cent(700)).freq == pytest.approx(c.freq * 2 ** (7 / 12))


# ------------------------------------------------- handles and sets of node ids

@pytest.mark.parametrize('kind', [TemporalUnit, CompositionalUnit])
def test_a_handle_and_its_id_are_one_member_of_a_set(kind):
    unit = kind(tempus='4/4', prolatio=(1, 1, 1))
    for handle in unit.leaves:
        assert handle == handle.id and hash(handle) == hash(handle.id)
        assert handle.id in {handle} and handle in {handle.id}
        assert {handle: 'x'}[handle.id] == 'x'
    assert unit.leaves == unit.leaves.ids
    assert hash(unit.leaves) == hash(unit.leaves.ids)
    assert unit.leaves.ids in {unit.leaves}


def test_handles_of_two_units_stay_two_members_of_a_set():
    a, b = TemporalUnit(prolatio=(1, 1)), TemporalUnit(prolatio=(1, 1))
    first_a, first_b = a.leaves[0], b.leaves[0]
    assert first_a.id == first_b.id and first_a != first_b
    assert len({first_a, first_b, a.leaves[0]}) == 2
    assert len({a.leaves, b.leaves}) == 2


# ----------------------------------------------------------- public name lists

@pytest.mark.parametrize('name, some', [
    ('klotho.chronos.temporal_units', {'TemporalUnit', 'decompose', 'convolve'}),
    ('klotho.chronos.rhythm_trees', {'RhythmTree', 'Meas', 'autoref', 'segment'}),
    ('klotho.chronos.rhythm_pairs', {'RhythmPair'}),
    ('klotho.topos.types', {'Unit'}),
    ('klotho.topos', {'Unit', 'Pattern'}),
    ('klotho.types', {'Unit', 'frequency'}),
])
def test_a_star_import_brings_the_public_names_and_only_those(name, some):
    module = importlib.import_module(name)
    names = {}
    exec(f'from {name} import *', names)
    assert some <= set(names)
    assert set(module.__all__) <= set(names)
    assert len(module.__all__) == len(set(module.__all__))
    assert not [n for n in module.__all__ if n.startswith('_')]


@pytest.mark.parametrize('package', ['temporal_units', 'rhythm_trees'])
def test_every_public_verb_is_listed(package):
    module = importlib.import_module(f'klotho.chronos.{package}')
    algorithms = importlib.import_module(f'klotho.chronos.{package}.algorithms')
    verbs = {n for n, v in vars(algorithms).items()
             if callable(v) and not isinstance(v, type) and not n.startswith('_')
             and getattr(v, '__module__', None) == algorithms.__name__}
    verbs.discard('clean_subdivs')   # a stub that returns None
    assert verbs <= set(module.__all__)
