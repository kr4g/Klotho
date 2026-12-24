"""Graph payload reads are read-only everywhere, directed questions are refused
on undirected graphs, and ``to_directed`` copies what it hands over.

Docket: AUD-65 (three writable back doors), AUD-67 and LAYER-29 (undirected
graphs answered directed questions), AUD-156 (``to_directed`` aliased its
source). Every expected value is written by hand from the small graphs built
here.
"""

from types import MappingProxyType

import pytest

from klotho.chronos import RhythmTree
from klotho.topos.graphs import Graph
from klotho.topos.graphs.lattices import Lattice
from klotho.utils.algorithms.graphs import _edge_weight


def _path(directed):
    """a -> b -> c, weights 2.5 and 4.0."""
    g = Graph.digraph() if directed else Graph()
    a, b, c = (g.add_node(name=n) for n in 'abc')
    g.add_edge(a, b, weight=2.5)
    g.add_edge(b, c, weight=4.0)
    return g, a, b, c


# --- payload views ----------------------------------------------------------

@pytest.mark.parametrize('directed', [False, True])
def test_every_payload_read_refuses_a_write(directed):
    g, a, b, _ = _path(directed)
    views = [g.nodes[a], dict(g.nodes_with_data())[a], g.edges[a, b],
             next(iter(g.edges(data=True)))[2]]
    for view in views:
        with pytest.raises(TypeError):
            view['name'] = 'x'
    assert g.nodes[a]['name'] == 'a'
    assert dict(g.edges[a, b]) == {'weight': 2.5}


def test_a_rhythm_tree_cannot_be_written_through_nodes_with_data():
    rt = RhythmTree(meas='4/4', subdivisions=(1, 1))
    leaf = rt.leaf_nodes[0]
    with pytest.raises(TypeError):
        dict(rt.nodes_with_data())[leaf]['proportion'] = 3
    assert rt.durations == RhythmTree(meas='4/4', subdivisions=(1, 1)).durations


def test_a_lattice_edge_payload_refuses_a_write():
    lat = Lattice(dimensionality=1, resolution=1)
    edges = list(lat.edges(data=True))
    assert len(edges) == 2                       # -1 -- 0 -- 1
    for _, _, payload in edges:
        with pytest.raises(TypeError):
            payload['weight'] = 9


@pytest.mark.parametrize('directed', [False, True])
def test_weights_survive_the_views(directed):
    """Consumers that asked ``isinstance(data, dict)`` would read every edge as
    unweighted, or drop its attributes, with nothing raised."""
    g, a, b, c = _path(directed)
    assert _edge_weight(g, a, b) == 2.5
    again = Graph.from_edges(list(g.edges(data=True)), node_mode='id', directed=directed)
    assert sorted(d['weight'] for _, _, d in again.edges(data=True)) == [2.5, 4.0]
    both = Graph.from_nodes_edges(nodes=list(g.nodes_with_data()),
                                  edges=list(g.edges(data=True)),
                                  node_mode='id', directed=directed)
    assert [d['name'] for _, d in both.nodes_with_data()] == ['a', 'b', 'c']


# --- directed questions -----------------------------------------------------

@pytest.mark.parametrize('ask', [
    lambda g, n: g.descendants(n),
    lambda g, n: g.ancestors(n),
    lambda g, n: list(g.topological_sort()),
    lambda g, n: g.subgraph(n),
], ids=['descendants', 'ancestors', 'topological_sort', 'subgraph'])
def test_an_undirected_graph_refuses_a_directed_question(ask):
    g, _, b, _ = _path(directed=False)
    for _ in range(2):                           # a refusal must not be cached as ()
        with pytest.raises(TypeError, match=r'^\w+\(\) needs a directed graph'):
            ask(g, b)
    with pytest.raises(TypeError, match='Lattice'):
        ask(Lattice(dimensionality=1, resolution=1), 0)


def test_a_directed_graph_still_answers():
    g, a, b, c = _path(directed=True)
    assert set(g.descendants(a)) == {b, c}
    assert set(g.ancestors(c)) == {a, b}
    assert list(g.topological_sort()) == [a, b, c]
    assert g.descendants(999) == () == g.ancestors(-1)      # an absent node reaches nothing


def test_a_node_argument_that_is_not_an_id_is_an_error_not_an_empty_answer():
    g, *_ = _path(directed=True)
    with pytest.raises(TypeError):
        g.descendants('a')


# --- to_directed ------------------------------------------------------------

@pytest.mark.parametrize('directed', [False, True])
def test_to_directed_shares_no_payload_with_its_source(directed):
    g, a, b, _ = _path(directed)
    d = g.to_directed()
    d._rx.get_node_data(a)['name'] = 'changed'
    d._rx.get_edge_data(a, b)['weight'] = -1.0
    assert g.nodes[a]['name'] == 'a'
    assert g.edges[a, b]['weight'] == 2.5


def test_views_are_mapping_proxies():
    g, a, b, _ = _path(directed=True)
    assert type(g.edges[a, b]) is MappingProxyType
