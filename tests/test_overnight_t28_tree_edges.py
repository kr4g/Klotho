"""T28: three edge cases of the bare ``Tree`` queries and one mutator.

Docket rows: TREE-6 / AUD-157 (``prune_leaves`` removes the root of a
root-only tree), TREE-7 (``siblings`` of a child of the root, whose id is 0),
TREE-10 (``parent`` of a node that is not in the tree).

Expected values are hand-derived from the trees' literal shapes, never from
running the methods under test.
"""
import pytest

from klotho.topos.graphs.trees.trees import Tree


# -- TREE-6 / AUD-157 -----------------------------------------------------

def test_prune_leaves_keeps_the_root_of_a_root_only_tree():
    # A tree that is only its root has no level to prune: the root must stay.
    t = Tree(7, ())
    root = t.root
    t.prune_leaves(1)
    assert list(t.nodes) == [root]


def test_prune_leaves_root_only_tree_reports_no_phantom_leaf():
    # leaf_nodes must agree with the graph: the root, which is still there.
    t = Tree(7, ())
    root = t.root
    t.prune_leaves(1)
    assert t.leaf_nodes == (root,)
    assert root in t


def test_prune_leaves_large_n_on_root_only_tree_keeps_the_root():
    t = Tree(7, ())
    root = t.root
    t.prune_leaves(5)
    assert list(t.nodes) == [root]


def test_prune_leaves_repeated_on_two_node_tree_keeps_the_root():
    # Tree(7, (1,)) is a root with one child. Round one removes the child;
    # a second call has only the root left and must not remove it.
    t = Tree(7, (1,))
    root = t.root
    t.prune_leaves(1)
    assert list(t.nodes) == [root]
    t.prune_leaves(1)
    assert list(t.nodes) == [root]
    assert t.leaf_nodes == (root,)


def test_prune_leaves_still_prunes_one_level_of_a_deeper_tree():
    # Tree(4, (1, (2, (1, 1)), 1)): root -> [1, 2 -> [1, 1], 1].
    # One round removes every leaf: the three leaves at depth 1 under the
    # root (first and last child) and the two under the group. Left: the
    # root and the group node, which is now a leaf. Two nodes.
    t = Tree(4, (1, (2, (1, 1)), 1))
    t.prune_leaves(1)
    assert t.number_of_nodes() == 2
    assert len(t.leaf_nodes) == 1


# -- TREE-7 ---------------------------------------------------------------

def test_siblings_of_a_child_of_the_root_are_the_other_root_children():
    # Tree(4, (1, (2, (1, 1)), 1)): the root has three children. The first
    # child's siblings are the other two, in left-to-right order.
    t = Tree(4, (1, (2, (1, 1)), 1))
    first, middle, last = t.successors(t.root)
    assert t.siblings(first) == (middle, last)


def test_siblings_of_last_child_of_the_root():
    t = Tree(4, (1, (2, (1, 1)), 1))
    first, middle, last = t.successors(t.root)
    assert t.siblings(last) == (first, middle)


def test_siblings_of_the_root_is_empty():
    t = Tree(4, (1, (2, (1, 1)), 1))
    assert t.siblings(t.root) == ()


def test_siblings_of_a_deeper_node_unchanged():
    t = Tree(4, (1, (2, (1, 1)), 1))
    _, middle, _ = t.successors(t.root)
    a, b = t.successors(middle)
    assert t.siblings(a) == (b,)


# -- TREE-10 --------------------------------------------------------------

@pytest.mark.parametrize('missing', [99, -1, 2 ** 70])
def test_parent_of_a_missing_node_raises_like_ancestors(missing):
    t = Tree(4, (1, (2, (1, 1)), 1))
    with pytest.raises(ValueError, match='not found'):
        t.parent(missing)


def test_parent_of_the_root_is_still_none():
    t = Tree(4, (1, (2, (1, 1)), 1))
    assert t.parent(t.root) is None


def test_parent_of_a_removed_node_raises():
    # A node id that existed and was removed is absent; parent() must not
    # report it as a root (None).
    t = Tree(4, (1, (2, (1, 1)), 1))
    first, middle, last = t.successors(t.root)
    assert t.parent(last) == t.root  # warms the cache before the removal
    t.remove_subtree(last)
    with pytest.raises(ValueError, match='not found'):
        t.parent(last)


def test_siblings_of_a_missing_node_raises():
    t = Tree(4, (1, (2, (1, 1)), 1))
    with pytest.raises(ValueError, match='not found'):
        t.siblings(99)
