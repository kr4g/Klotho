"""A name written on a ParameterTree through a node-data door is a field at once.

Docket: AF35-11. The value used to sit out of sight until some later write used
the same name, and then appeared as though it had been set all along.
"""

import pytest

from klotho.thetos.parameters import ParameterTree

DOORS = {
    'set_node_data': lambda t: t.set_node_data(1, amp=0.9),
    'update_node_data': lambda t: t.update_node_data(1, {'amp': 0.9}),
    'replace_node_data': lambda t: t.replace_node_data(1, {'amp': 0.9}),
    'replace_node': lambda t: t.replace_node(1, amp=0.9),
}


@pytest.mark.parametrize('door', DOORS)
def test_the_value_reads_at_once_and_stays_the_same(door):
    tree = ParameterTree(1, (1, 1))
    DOORS[door](tree)
    assert tree.get_pfield(1, 'amp') == 0.9 and 'amp' in tree.pfields
    tree.set_pfields(2, amp=0.2)
    assert [tree.get_pfield(n, 'amp') for n in (1, 2)] == [0.9, 0.2]


def test_a_new_child_brings_its_fields():
    tree = ParameterTree(1, (1, 1))
    child = tree.add_child(tree.root, amp=0.9)
    assert tree.get_pfield(child, 'amp') == 0.9


def test_a_meta_field_stays_a_meta_field():
    tree = ParameterTree(1, (1, 1))
    tree.set_mfields(1, group='x')
    assert tree.pfields == [] and tree.get_mfield(1, 'group') == 'x'


def test_a_label_is_no_field():
    tree = ParameterTree(1, (1, 1))
    tree.add_child(tree.root, label=2)
    assert tree.pfields == []


def test_what_a_grafted_rhythm_carries_is_no_parameter():
    from klotho.chronos import RhythmTree
    tree = ParameterTree(1, (1, 1))
    tree.graft_subtree(1, RhythmTree(subdivisions=(1, 1)))
    assert tree.pfields == []


def test_a_child_put_between_others_brings_its_fields():
    tree = ParameterTree(1, (1, 1))
    child = tree.insert_child(tree.root, 1, amp=0.9)
    assert [tree.get_pfield(n, 'amp') for n in tree.successors(tree.root)] == [None, 0.9, None]
    assert tree.get_pfield(child, 'amp') == 0.9


@pytest.mark.parametrize('put', ['graft_subtree', 'add_subtree'])
def test_a_plain_tree_put_in_brings_its_fields(put):
    from klotho.topos.graphs import Tree
    figure = Tree(1, (1, 1))
    figure.set_node_data(1, amp=0.4)
    tree = ParameterTree(1, (1, 1))
    getattr(tree, put)(1, figure)
    assert tree.pfields == ['amp']
    assert [tree.get_pfield(n, 'amp') for n in tree.leaf_nodes].count(0.4) == 1
