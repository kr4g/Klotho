"""A group drops nothing in silence, and an exported lattice has its own nodes."""
import pytest

from klotho.topos.graphs import Lattice
from klotho.topos.graphs.trees import Group, Tree


@pytest.mark.parametrize('pair', [(4, (1,), 3), (4, (1, (2, (1, 1), 3))), (4, 1, 1)])
def test_a_group_of_three_is_refused(pair):
    with pytest.raises(ValueError, match='3 elements'):
        Group(pair)


def test_a_group_of_two_is_unchanged():
    group = Group((4, (1, (2, (1, 1)))))
    assert (group.D, group.S) == (4, (1, (2, (1, 1))))


def test_a_lattice_square_exports_as_four_nodes_and_four_edges():
    square = Lattice(2, 1, bipolar=False).to_networkx()
    assert (square.number_of_nodes(), square.number_of_edges()) == (4, 4)
    where = {n: data['coord'] for n, data in square.nodes(data=True)}
    assert sorted(where.values()) == [(0, 0), (0, 1), (1, 0), (1, 1)]
    for u, v in square.edges:                       # neighbours differ by one step
        assert sum(abs(a - b) for a, b in zip(where[u], where[v])) == 1


def test_a_tree_exports_as_before():
    tree = Tree(4, (1, (2, (1, 1)))).to_networkx()
    assert tree.is_directed() and tree.number_of_nodes() == 5
    assert dict(tree.out_degree()) == {0: 2, 1: 0, 2: 2, 3: 0, 4: 0}
