"""F18 / docket RT-15: ``Tree._add_child_raw`` hands the layer pipeline the
CHILD it is adding, not the parent it is adding to.

The layer protocol (:class:`~klotho.topos.graphs.trees.layers.TreeLayer`)
calls ``normalize_attrs(tree, node, attrs, op)`` and
``validate_attrs(tree, node, attrs, op)`` with ``node`` = the node whose data
is being written. Every other write path honours that; ``_add_child_raw``
passed ``parent``. It was harmless only because the one position-dependent
rule that existed (``RhythmLayer``'s leaf-only tie check) short-circuits on
``op == 'add_child'``. Any rule that reads the node's position -- its depth,
its parent, whether it is a leaf -- examined the wrong node: it accepted an
invalid child and refused a valid one. OPS-2 (positional augmentation and
insertion) is the first planned consumer of exactly that kind of rule.

Every expected value below comes from the layer protocol and a hand count of
the tree's shape, never from running the code under test: the node handed to
the hooks must be the id ``add_child`` returns; a child of a depth-2 node is
at depth 3; a node that has just been added has no children.
"""

import pytest

from klotho.chronos import RhythmTree as RT
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos import ParameterTree as PT
from klotho.tonos import HarmonicTree
from klotho.topos.graphs.trees import Tree, TreeLayer


class _Recorder(TreeLayer):
    """Record, for each ``add_child`` write, the node each hook was handed
    and where that node stood in the tree at the moment it was checked."""

    def __init__(self):
        self.normalized = []
        self.validated = []

    def normalize_attrs(self, tree, node, attrs, op):
        if op == 'add_child':
            self.normalized.append(node)
        return attrs

    def validate_attrs(self, tree, node, attrs, op):
        if op == 'add_child':
            present = node in tree
            self.validated.append({
                'node': node,
                'parent': tree.parent(node) if present else 'absent',
                'out_degree': tree.out_degree(node) if present else None,
            })


class _MaxDepth(TreeLayer):
    """A position-dependent rule: no node may sit deeper than ``limit``."""

    def __init__(self, limit):
        self.limit = limit

    def validate_attrs(self, tree, node, attrs, op):
        if tree.depth_of(node) > self.limit:
            raise ValueError(f"node would sit at depth > {self.limit}")


class _LeafOnly(TreeLayer):
    """A position-dependent rule: only a leaf may be written. A freshly
    added child is always a leaf, so ``add_child`` must always pass it."""

    def validate_attrs(self, tree, node, attrs, op):
        if tree.out_degree(node) > 0:
            raise ValueError("only a leaf may be written")


def _rhythm():
    return RT(meas='4/4', subdivisions=(1, 1)), {'proportion': 2}


def _harmonic():
    return HarmonicTree(1, (3, 5)), {'factor': 7}


def _parameter():
    return PT(1, (1, 1)), {}


def _plain():
    return Tree(1, (2, 3)), {'label': 4}


def _compositional():
    return UC(tempus='4/4', prolatio=(1, 1))._rt, {'proportion': 3}


TREES = pytest.mark.parametrize(
    'make', [_rhythm, _harmonic, _parameter, _plain, _compositional],
    ids=['RhythmTree', 'HarmonicTree', 'ParameterTree', 'Tree',
         'CompositionalTree'])


def _add_with_recorder(make):
    tree, attrs = make()
    rec = tree.attach_layer(_Recorder())
    parent = tree.root
    child = tree.add_child(parent, **attrs)
    return tree, rec, parent, child


@TREES
def test_validate_attrs_is_handed_the_new_child(make):
    tree, rec, parent, child = _add_with_recorder(make)
    assert [v['node'] for v in rec.validated] == [child]


@TREES
def test_normalize_attrs_is_handed_the_new_child(make):
    tree, rec, parent, child = _add_with_recorder(make)
    assert rec.normalized == [child]


@TREES
def test_the_child_is_attached_under_its_parent_when_validated(make):
    """A position-dependent rule needs to see WHERE the child lands."""
    tree, rec, parent, child = _add_with_recorder(make)
    assert rec.validated[-1]['parent'] == parent


@TREES
def test_the_child_is_a_leaf_when_validated(make):
    tree, rec, parent, child = _add_with_recorder(make)
    assert rec.validated[-1]['out_degree'] == 0


def test_a_position_dependent_rule_refuses_an_invalid_child():
    # (4 (1 (1 (1 1)))): root depth 0, node 2 depth 1, its leaves depth 2.
    rt = RT(meas='4/4', subdivisions=(1, (1, (1, 1))))
    deep_leaf = rt.successors(rt.successors(rt.root)[1])[0]
    assert rt.depth_of(deep_leaf) == 2
    rt.attach_layer(_MaxDepth(2))
    # The child would sit at depth 3. Checked against the parent (depth 2),
    # it slipped through.
    with pytest.raises(ValueError, match='depth > 2'):
        rt.add_child(deep_leaf, proportion=1)


def test_a_position_dependent_rule_accepts_a_valid_child():
    rt = RT(meas='4/4', subdivisions=(1, 1))
    rt.attach_layer(_LeafOnly())
    # The new child is a leaf. Checked against the parent (which has two
    # children), it was refused.
    child = rt.add_child(rt.root, proportion=1)
    assert child in rt.successors(rt.root)


def test_insert_child_validates_the_node_it_allocates():
    rt = RT(meas='4/4', subdivisions=(1, 1, 1))
    rec = rt.attach_layer(_Recorder())
    before = set(rt.nodes)
    rt.insert_child(rt.root, 1, proportion=2)
    (allocated,) = set(rt.nodes) - before
    assert [v['node'] for v in rec.validated] == [allocated]


def test_subdivide_validates_each_new_child_not_the_leaf_it_grows_from():
    rt = RT(meas='4/4', subdivisions=(1, 1))
    leaf = rt.successors(rt.root)[0]
    rec = rt.attach_layer(_Recorder())
    before = set(rt.nodes)
    rt.subdivide(leaf, (1, 2))
    new = set(rt.nodes) - before
    assert sorted(v['node'] for v in rec.validated) == sorted(new)


# ----------------------------------------------------------------------
# A refused child leaves the tree exactly as it found it.
#
# Validating the child means the child exists before it is checked, so a
# refusal has to undo the allocation. These pin that: the node set, the
# edges and the rhythm are unchanged, and the rustworkx free list is too --
# the next successful add gets the SAME id it gets on an identical tree that
# never saw the refused call. (Child order is ascending id, so a disturbed
# free list would reorder siblings in silence.)
# ----------------------------------------------------------------------

def _tree_with_freed_ids():
    rt = RT(meas='4/4', subdivisions=(1, 1, 1, 1))
    rt.remove_subtree(1)
    rt.remove_subtree(3)
    return rt


def _snapshot(rt):
    return (sorted(rt.nodes), sorted(rt._rx.edge_list()), str(rt.group),
            tuple(rt.durations))


REFUSALS = pytest.mark.parametrize('bad', [
    {'proportion': 0},          # refused by RhythmLayer.validate_attrs
    {'label': 1},               # refused by RhythmLayer.normalize_attrs
], ids=['validate-refuses', 'normalize-refuses'])


@REFUSALS
def test_a_refused_child_leaves_the_tree_unchanged(bad):
    rt = _tree_with_freed_ids()
    before = _snapshot(rt)
    with pytest.raises(ValueError):
        rt.add_child(rt.root, **bad)
    assert _snapshot(rt) == before


@REFUSALS
def test_a_refused_child_leaves_the_free_list_unchanged(bad):
    control = _tree_with_freed_ids()
    expected = control.add_child(control.root, proportion=5)

    rt = _tree_with_freed_ids()
    with pytest.raises(ValueError):
        rt.add_child(rt.root, **bad)
    assert rt.add_child(rt.root, proportion=5) == expected


def test_a_refused_child_by_a_position_rule_leaves_the_tree_unchanged():
    rt = RT(meas='4/4', subdivisions=(1, (1, (1, 1))))
    deep_leaf = rt.successors(rt.successors(rt.root)[1])[0]
    rt.attach_layer(_MaxDepth(2))
    before = _snapshot(rt)
    with pytest.raises(ValueError):
        rt.add_child(deep_leaf, proportion=1)
    assert _snapshot(rt) == before


def test_a_missing_parent_leaves_no_orphan_node():
    """Pre-existing, closed by the same rollback: ``add_child`` on a parent
    the tree does not have raised KeyError AFTER allocating the child, and
    the allocated node stayed in the graph as a second parentless node."""
    rt = RT(meas='4/4', subdivisions=(1, 1))
    before = sorted(rt.nodes)
    with pytest.raises(KeyError):
        rt.add_child(999, proportion=1)
    assert sorted(rt.nodes) == before
