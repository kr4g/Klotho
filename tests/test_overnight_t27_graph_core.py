"""T27 -- GraphCore read surface: read-only payload views, narrowed excepts,
directed-only questions refused on undirected graphs, and payload-independent
``to_directed`` copies.

Docket rows: AUD-65, AUD-67, LAYER-29, AUD-156.

Every expected value below is hand-derived from the row text or the doctrine
("node views are read-only; route writes through the sanctioned setters"),
never from running the code under test.
"""
import pytest

from klotho.topos.graphs import Graph
from klotho.chronos import RhythmTree
from klotho.utils.algorithms.graphs import _edge_weight


def _line_graph(directed):
    g = Graph(directed=directed)
    a = g.add_node(label='a')
    b = g.add_node(label='b')
    c = g.add_node(label='c')
    g.add_edge(a, b, weight=2.5)
    g.add_edge(b, c, weight=4.0)
    return g, a, b, c


# ---------------------------------------------------------------- AUD-65

def test_aud65_nodes_with_data_payload_is_read_only():
    g, a, _, _ = _line_graph(directed=False)
    payloads = dict(g.nodes_with_data())
    with pytest.raises(TypeError):
        payloads[a]['label'] = 'z'
    assert g[a]['label'] == 'a'


def test_aud65_nodes_with_data_on_rhythm_tree_cannot_rewrite_proportion():
    rt = RhythmTree(meas='1/1', subdivisions=(1, 1))
    leaf = rt.leaf_nodes[0]
    payloads = dict(rt.nodes_with_data())
    with pytest.raises(TypeError):
        payloads[leaf]['proportion'] = 5


def test_aud65_edge_view_call_payload_is_read_only():
    g, a, b, _ = _line_graph(directed=True)
    rows = {(u, v): d for u, v, d in g.edges(data=True)}
    with pytest.raises(TypeError):
        rows[(a, b)]['weight'] = 99


def test_aud65_edge_view_getitem_payload_is_read_only():
    g, a, b, _ = _line_graph(directed=True)
    with pytest.raises(TypeError):
        g.edges[a, b]['weight'] = 99


def test_aud65_read_only_views_still_read():
    g, a, b, c = _line_graph(directed=True)
    assert g.edges[a, b]['weight'] == 2.5
    assert {(u, v): d['weight'] for u, v, d in g.edges(data=True)} == {(a, b): 2.5, (b, c): 4.0}
    assert {n: d['label'] for n, d in g.nodes_with_data()} == {a: 'a', b: 'b', c: 'c'}


def test_aud65_edge_weight_helper_reads_through_read_only_view():
    # Guard: _edge_weight used isinstance(..., dict); a read-only view must not
    # turn every weighted traversal weight-blind (default 1.0).
    g, a, b, c = _line_graph(directed=False)
    assert _edge_weight(g, a, b) == 2.5
    assert _edge_weight(g, b, c) == 4.0


# ---------------------------------------------------------------- AUD-67

def test_aud67_descendants_refused_on_undirected_graph():
    g, a, _, _ = _line_graph(directed=False)
    with pytest.raises(TypeError):
        g.descendants(a)


def test_aud67_ancestors_refused_on_undirected_graph():
    g, _, _, c = _line_graph(directed=False)
    with pytest.raises(TypeError):
        g.ancestors(c)


def test_aud67_refusal_is_not_cached_as_an_empty_answer():
    g, a, _, _ = _line_graph(directed=False)
    for _ in range(2):
        with pytest.raises(TypeError):
            g.descendants(a)


def test_aud67_wrong_type_node_is_a_type_error_not_empty():
    g, _, _, _ = _line_graph(directed=True)
    with pytest.raises(TypeError):
        g.descendants('a')
    with pytest.raises(TypeError):
        g.ancestors('a')


def test_aud67_absent_node_keeps_the_documented_empty_answer():
    g, a, b, c = _line_graph(directed=True)
    assert g.descendants(999) == ()
    assert g.ancestors(999) == ()
    assert g.descendants(-1) == ()
    assert g.ancestors(-1) == ()


def test_aud67_directed_reachability_unchanged():
    g, a, b, c = _line_graph(directed=True)
    assert set(g.descendants(a)) == {b, c}
    assert set(g.ancestors(c)) == {a, b}


# ---------------------------------------------------------------- LAYER-29

def test_layer29_topological_sort_refused_on_undirected_graph():
    g, _, _, _ = _line_graph(directed=False)
    with pytest.raises(TypeError):
        list(g.topological_sort())


def test_layer29_topological_sort_directed_respects_every_edge():
    g = Graph(directed=True)
    n = [g.add_node() for _ in range(4)]
    for u, v in [(n[2], n[0]), (n[0], n[3]), (n[2], n[1]), (n[1], n[3])]:
        g.add_edge(u, v)
    order = list(g.topological_sort())
    pos = {x: i for i, x in enumerate(order)}
    assert sorted(order) == sorted(n)
    for u, v in [(n[2], n[0]), (n[0], n[3]), (n[2], n[1]), (n[1], n[3])]:
        assert pos[u] < pos[v]


# ---------------------------------------------------------------- AUD-156

@pytest.mark.parametrize('directed', [False, True])
def test_aud156_to_directed_node_payloads_independent(directed):
    g, a, _, _ = _line_graph(directed=directed)
    d = g.to_directed()
    # Stand-in for an internal in-place writer (RhythmTree._evaluate style).
    g._rx.get_node_data(a)['label'] = 'CHANGED'
    assert d[a]['label'] == 'a'


@pytest.mark.parametrize('directed', [False, True])
def test_aud156_to_directed_edge_payloads_independent(directed):
    g, a, b, _ = _line_graph(directed=directed)
    d = g.to_directed()
    g._rx.get_edge_data(a, b)['weight'] = -1.0
    assert d.edges[a, b]['weight'] == 2.5


def test_aud156_to_directed_copies_values():
    g, a, b, c = _line_graph(directed=False)
    d = g.to_directed()
    assert d.is_directed()
    assert {n: d[n]['label'] for n in d.nodes} == {a: 'a', b: 'b', c: 'c'}
    assert d.edges[a, b]['weight'] == 2.5


# ------------------------------------- review round 1: round-trip through views
# The read-only views hand out ``Mapping`` payloads, not ``dict``. The builders
# that accept "(u, v, attrs)" / "(node, attrs)" entries must keep accepting a
# graph's own view output: the expected attrs are the ones put in by hand above.

@pytest.mark.parametrize('directed', [True, False])
def test_review_from_edges_round_trip_keeps_edge_attrs(directed):
    g, a, b, c = _line_graph(directed)
    h = Graph.from_edges(list(g.edges(data=True)), directed=directed, node_mode='id')
    got = {(u, v): dict(d) for u, v, d in h.edges(data=True)}
    assert got == {(0, 1): {'weight': 2.5}, (1, 2): {'weight': 4.0}}


def test_review_from_edges_accepts_edge_getitem_payload():
    g, a, b, c = _line_graph(True)
    h = Graph.from_edges([(a, b, g.edges[a, b])], directed=True, node_mode='id')
    assert dict(h.edges[0, 1]) == {'weight': 2.5}


@pytest.mark.parametrize('mode', ['id', 'label'])
def test_review_from_nodes_edges_accepts_nodes_with_data(mode):
    g = Graph(directed=True)
    g.add_node(label='a', w=1)
    g.add_node(label='b', w=2)
    h = Graph.from_nodes_edges(nodes=list(g.nodes_with_data()), edges=[],
                               directed=True, node_mode=mode)
    got = sorted((dict(d) for _, d in h.nodes_with_data()), key=lambda d: d['w'])
    # In label mode the entry's attrs are applied over {node_key: id}, so the
    # stored 'label' wins either way.
    assert got == [{'label': 'a', 'w': 1}, {'label': 'b', 'w': 2}]


def test_review_refusal_does_not_recommend_to_directed():
    # to_directed() keeps only the stored orientation of each undirected edge,
    # and raises on Lattice; it is not a fix for an undirected descendants().
    g, a, b, c = _line_graph(False)
    with pytest.raises(TypeError) as exc:
        g.descendants(a)
    assert 'to_directed' not in str(exc.value)
    assert 'neighbors()' in str(exc.value)


# ------------------------------------- review round 2: the architecture doc
# docs/architecture/01_TOPOS.md is the reader's map of the graph core. These pin
# the claims this change made true, so the doc cannot drift back to "dict".

from pathlib import Path

_TOPOS_DOC = Path(__file__).resolve().parent.parent / 'docs' / 'architecture' / '01_TOPOS.md'


def _doc_block(text, start_marker, end_marker):
    i = text.index(start_marker)
    j = text.index(end_marker, i + len(start_marker))
    return text[i:j]


def test_review_doc_edge_view_getitem_is_mappingproxy():
    text = _TOPOS_DOC.read_text()
    block = _doc_block(text, 'class GraphEdgeView {', '}')
    getitem = [ln.strip() for ln in block.splitlines() if '__getitem__' in ln]
    assert getitem == ['+__getitem__(edge) MappingProxyType']


def test_review_doc_read_only_section_covers_edges_and_nodes_with_data():
    text = _TOPOS_DOC.read_text()
    section = _doc_block(text, '### Payload Access Is Read-Only', '\n### ')
    for claim in ('graph.edges[u, v]', 'edges(data=True)', 'nodes_with_data()',
                  'MappingProxyType', 'remove_edge', 'add_edge'):
        assert claim in section, claim
