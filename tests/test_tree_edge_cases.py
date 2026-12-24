"""``Tree`` at its edges: a bare root, the children of the root, a node that is
not there.

Docket: TREE-6 / AUD-157 (``prune_leaves`` deleted the root), TREE-7
(``siblings`` took every child of the root for the root), TREE-10 (``parent`` of
an absent node said ``None``, which means "the root").

The tree used throughout, by hand::

    0:4 -- 1:1
        -- 2:2 -- 3:1
               -- 4:1
        -- 5:1
"""

import pytest

from klotho.topos.graphs.trees import Tree


def _tree():
    t = Tree(4, (1, (2, (1, 1)), 1))
    assert tuple(t.successors(t.root)) == (1, 2, 5)     # the ids drawn above
    return t


@pytest.mark.parametrize('n', [1, 2, 50])
def test_pruning_a_bare_root_leaves_the_root(n):
    t = Tree(7, ())
    t.prune_leaves(n)
    assert list(t.nodes) == [t.root]
    assert tuple(t.leaf_nodes) == (t.root,)
    assert t[t.root]['label'] == 7


def test_pruning_stops_at_the_root_and_stays_there():
    t = _tree()
    t.prune_leaves(1)                                   # 1, 3, 4, 5 go; 2 becomes a leaf
    assert set(t.nodes) == {0, 2}
    t.prune_leaves(1)
    t.prune_leaves(1)
    assert list(t.nodes) == [0] == list(t.leaf_nodes)


def test_pruning_past_the_root_in_one_call_stops_at_the_root():
    t = _tree()                                         # three levels
    t.prune_leaves(9)
    assert list(t.nodes) == [0] == list(t.leaf_nodes)


def test_children_of_the_root_have_siblings():
    t = _tree()
    assert t.siblings(1) == (2, 5)
    assert t.siblings(2) == (1, 5)
    assert t.siblings(5) == (1, 2)


def test_siblings_elsewhere():
    t = _tree()
    assert t.siblings(3) == (4,)
    assert t.siblings(t.root) == ()


@pytest.mark.parametrize('absent', [99, -1, 2 ** 70])
def test_an_absent_node_has_no_parent_to_report(absent):
    t = _tree()
    for ask in (t.parent, t.siblings, t.ancestors):
        for _ in range(2):                              # nor may the refusal be cached as None
            with pytest.raises(ValueError, match='not found in tree'):
                ask(absent)
    assert t.parent(t.root) is None


def test_a_removed_node_is_absent():
    t = _tree()
    assert t.parent(3) == 2
    t.prune_leaves(1)
    with pytest.raises(ValueError, match='not found in tree'):
        t.parent(3)
