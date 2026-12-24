"""A copy of any graph-backed object answers what the original answers, and a
part of a tree is a tree of the same kind.

Docket: AUD-64 / LAYER-18 (copies of lattices, combination sets and fields
arrived without their own state), AUD-66 (``subgraph`` of a tree subclass was a
bare ``Tree``).
"""

import copy
from fractions import Fraction as F

import numpy as np
import pytest

from klotho.chronos import RhythmTree
from klotho.thetos import CompositionalUnit
from klotho.thetos.parameters import ParameterTree
from klotho.thetos.parameters.parameter_fields import ParameterField
from klotho.tonos import HarmonicTree, Hexany, ToneLattice, Tonnetz
from klotho.topos import CombinationSet
from klotho.topos.graphs import Graph
from klotho.topos.graphs.lattices import Lattice
from klotho.topos.graphs.trees import Tree

both_ways = pytest.mark.parametrize('dup', [copy.deepcopy, lambda g: g.copy()], ids=['deepcopy', 'copy'])


@both_ways
@pytest.mark.parametrize('make', [
    lambda: Lattice(2, 1),
    lambda: ToneLattice(2, 1),
    lambda: Tonnetz(),
    lambda: ParameterField(2, 1, function=lambda x: x.sum(axis=1)),
], ids=['Lattice', 'ToneLattice', 'Tonnetz', 'ParameterField'])
def test_a_copied_lattice_reads_by_coordinate(make, dup):
    lat = make()
    twin = dup(lat)
    assert type(twin) is type(lat)
    assert list(twin.coords) == list(lat.coords)
    for coord in lat.coords:
        assert twin[coord] == lat[coord]
        assert sorted(twin.neighbors(coord)) == sorted(lat.neighbors(coord))


@both_ways
def test_a_copied_tone_lattice_keeps_its_ratios(dup):
    twin = dup(ToneLattice(2, 1))                    # axes 3 and 5, octave reduced
    assert twin[(1, 0)]['ratio'] == F(3, 2)
    assert twin[(0, 1)]['ratio'] == F(5, 4)


@both_ways
def test_a_copied_combination_set_keeps_its_combinations(dup):
    twin = dup(CombinationSet((1, 3, 5), 2))
    assert twin.combos == {(1, 3), (1, 5), (3, 5)}
    assert twin.factors == (1, 3, 5) and twin.rank == 2


@both_ways
def test_a_copied_cps_keeps_its_products(dup):
    cps = Hexany((1, 3, 5, 7))
    twin = dup(cps)
    assert sorted(twin.products) == [3, 5, 7, 15, 21, 35]
    assert twin.positions == cps.positions
    assert str(twin) == str(cps)


def test_a_copy_and_its_source_do_not_share_state():
    lat = Lattice(1, 1)
    twin = lat.copy()
    twin._coord_to_node.clear()
    twin._rx.get_node_data(0)['mark'] = 1
    assert (0,) in lat and 'mark' not in lat._rx.get_node_data(0)


def test_a_field_copy_can_take_another_function():
    field = ParameterField(1, 1, function=lambda x: x[:, 0], compute_all=True)
    twin = field.copy()
    twin.apply_function(lambda x: x[:, 0] + 10)
    assert np.isclose(field.get_field_value((1,)), 1.0)
    assert np.isclose(twin.get_field_value((1,)), 11.0)


# --- subgraph ----------------------------------------------------------------

def test_the_subgraph_of_a_rhythm_tree_is_a_rhythm_tree():
    rt = RhythmTree(meas='4/4', subdivisions=(1, (2, (1, 1.0, -2)), 1))
    group = [n for n in rt.nodes if n != rt.root and list(rt.successors(n))][0]
    part = rt.subgraph(group)
    assert type(part) is RhythmTree
    assert part.durations == (F(1, 8), F(1, 8), F(-1, 4))      # half a bar as 1 + 1 + 2
    assert part.subdivisions == (1, 1.0, -2)


def test_the_subgraph_of_every_tree_keeps_its_class_and_data():
    ht = HarmonicTree(1, (3, (5, (7, 11))))
    five = [n for n in ht.nodes if ht[n]['factor'] == 5][0]
    part = ht.subgraph(five)
    assert type(part) is HarmonicTree
    assert [part[n]['factor'] for n in part.nodes] == [5, 7, 11]

    pt = ParameterTree(1, ((1, (1, 1)), 1))
    pt.set_pfields(pt.leaf_nodes[0], amp=0.25)
    part = pt.subgraph(pt.parent(pt.leaf_nodes[0]))
    assert type(part) is ParameterTree
    assert part.get_pfield(part.leaf_nodes[0], 'amp') == 0.25

    uc = CompositionalUnit(tempus='4/4', prolatio=((1, (1, 1)), 1), pfields={'amp': 0.1})
    part = uc._rt.subgraph(uc._rt.parent(uc._rt.leaf_nodes[0]))
    assert type(part) is type(uc._rt) and len(part.leaf_nodes) == 2


def test_the_subgraph_of_a_plain_tree_and_graph():
    t = Tree(1, (2, (3, (4, 5))))
    part = t.subgraph(2)
    assert type(part) is Tree and [part[n]['label'] for n in part.nodes] == [3, 4, 5]
    g = Graph.digraph()
    a, b, c = (g.add_node(name=n) for n in 'abc')
    g.add_edge(b, c)
    part = g.subgraph(b)
    assert type(part) is Graph and [d['name'] for _, d in part.nodes(data=True)] == ['b', 'c']


def test_part_of_a_cps_is_a_plain_graph():
    cps = Hexany((1, 3, 5, 7))
    part = cps.subgraph(0)
    assert type(part) is Graph
    assert len(part) == 1 + len(cps.descendants(0))


@pytest.mark.parametrize('cls', [RhythmTree, HarmonicTree, ParameterTree])
def test_a_tree_subclass_is_not_built_from_a_bare_graph_in_silence(cls):
    g = Graph.digraph()
    a, b = g.add_node(label=1), g.add_node(label=1)
    g.add_edge(a, b)
    with pytest.raises(NotImplementedError, match=cls.__name__):
        cls._from_graph(g)
