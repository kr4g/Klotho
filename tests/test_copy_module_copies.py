"""``copy.copy`` gives a unit or a graph of its own, as ``.copy()`` does.

It used to give a second name for the same music: a note silenced in the
"copy" fell silent in the original.
"""
import copy

import pytest

from klotho.chronos import RhythmTree, TemporalBlock, TemporalUnit, TemporalUnitSequence
from klotho.thetos import CompositionalUnit
from klotho.topos.graphs import Lattice
from klotho.topos.graphs.trees import Tree

UNIT = dict(tempus='4/4', prolatio=(1, 2, 1), beat='1/4', bpm=60)


@pytest.mark.parametrize('cls', [TemporalUnit, CompositionalUnit])
def test_an_edit_of_a_copied_unit_stays_in_the_copy(cls):
    unit = cls(**UNIT)
    twin = copy.copy(unit)
    twin.make_rest(twin._rt.leaf_nodes[0])
    assert type(twin) is cls
    assert unit._rt.subdivisions == (1, 2, 1)
    assert twin._rt.subdivisions == (-1, 2, 1)


def test_fields_written_on_a_copy_stay_in_the_copy():
    unit = CompositionalUnit(**UNIT, pfields={'amp': 0.1})
    twin = copy.copy(unit)
    twin.set_pfields(twin._rt.root, amp=0.9)
    assert [e.pfields['amp'] for e in unit] == [0.1] * 3
    assert [e.pfields['amp'] for e in twin] == [0.9] * 3


@pytest.mark.parametrize('make', [
    lambda u: TemporalUnitSequence([u]), lambda u: TemporalBlock([u], sort_rows=False)],
    ids=['sequence', 'block'])
def test_a_copied_container_grows_alone(make):
    unit = TemporalUnit(**UNIT)
    whole = make(unit)
    twin = copy.copy(whole)
    twin.append(unit)
    assert (len(list(whole)), len(list(twin))) == (1, 2)


@pytest.mark.parametrize('make', [
    lambda: Tree(4, (1, 2, 1)), lambda: RhythmTree(subdivisions=(1, 2, 1))],
    ids=['tree', 'rhythm-tree'])
def test_a_note_added_to_a_copied_tree_stays_in_the_copy(make):
    tree = make()
    twin = copy.copy(tree)
    twin.remove_subtree(twin.leaf_nodes[0])
    assert (len(tree.leaf_nodes), len(twin.leaf_nodes)) == (3, 2)


def test_a_copied_lattice_is_still_one():
    twin = copy.copy(Lattice(2, 1, bipolar=False))
    assert type(twin) is Lattice and twin.number_of_nodes() == 4
