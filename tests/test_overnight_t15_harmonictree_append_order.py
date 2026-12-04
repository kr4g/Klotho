"""F24 / docket AF1-8: a ``HarmonicTree``'s ``harmonics`` and ``ratios`` come
back in tree order regardless of node-id history.

Child order in the ``Tree`` family is ascending node id, and rustworkx hands a
freed id back to the next allocation. So on a ``HarmonicTree`` that had lost a
node, ``add_child`` (and ``add_subtree``) put the new content wherever the
recycled id ranked -- usually in the MIDDLE -- and ``harmonics`` / ``ratios``
reported the chord with the right members in the wrong order, with nothing
raised. The composer added 11 after 3 and 7; the tree said 3, 11, 7.

Every expected value below is derived by hand from the order the composer
wrote, and from the harmonic arithmetic (a leaf's harmonic is the product of
the factors on its path; a ratio is that harmonic reduced into ``[1, equave)``).
None is read back from the code under test.
"""

from fractions import Fraction

from klotho.tonos import HarmonicTree


def _child_factors(ht, node):
    return tuple(ht[c]['factor'] for c in ht.successors(node))


def _three_then_seven():
    """``(3, 5, 7)`` with the middle leaf pruned: the composer now has 3, 7."""
    ht = HarmonicTree(1, (3, 5, 7))
    ht.prune(ht.leaf_nodes[1])
    return ht


# --- add_child after a removal --------------------------------------------

def test_harmonics_keep_the_appended_leaf_last():
    """3, 7, then 11 appended -> harmonics (3, 7, 11), not (3, 11, 7)."""
    ht = _three_then_seven()
    ht.add_child(ht.root, factor=11)
    assert ht.harmonics == (3, 7, 11)


def test_ratios_keep_the_appended_leaf_last():
    """Same edit with no equave: ratios are the raw harmonics, (3, 7, 11)."""
    ht = _three_then_seven()
    ht.add_child(ht.root, factor=11)
    assert ht.ratios == (3, 7, 11)


def test_equave_reduced_ratios_keep_the_appended_leaf_last():
    """With equave 2: 3 -> 3/2, 7 -> 7/4, 11 -> 11/8 (each reduced into [1, 2)),
    in the order written -- 3/2, 7/4, 11/8."""
    ht = HarmonicTree(1, (3, 5, 7), equave=2)
    ht.prune(ht.leaf_nodes[1])
    ht.add_child(ht.root, factor=11)
    assert ht.ratios == (Fraction(3, 2), Fraction(7, 4), Fraction(11, 8))


def test_the_tree_itself_places_the_appended_child_last():
    """"Tree order" is the tree's own order: the root's children read 3, 7, 11,
    and the edited tree is the tree the composer would have written."""
    ht = _three_then_seven()
    ht.add_child(ht.root, factor=11)
    assert _child_factors(ht, ht.root) == (3, 7, 11)
    assert ht.group == HarmonicTree(1, (3, 7, 11)).group


def test_add_child_returns_the_node_that_holds_the_new_content():
    """The returned id names the 11, and the 11 is the last leaf."""
    ht = _three_then_seven()
    new = ht.add_child(ht.root, factor=11)
    assert ht[new]['factor'] == 11
    assert new == ht.leaf_nodes[-1]


def test_two_appends_after_two_removals_keep_their_order():
    """The free list is LIFO, so two freed ids come back in reverse.
    (3, 5, 7, 9), prune 5 and 7, append 11 then 13 -> (3, 9, 11, 13)."""
    ht = HarmonicTree(1, (3, 5, 7, 9))
    five, seven = ht.leaf_nodes[1], ht.leaf_nodes[2]
    ht.prune(five)
    ht.prune(seven)
    ht.add_child(ht.root, factor=11)
    ht.add_child(ht.root, factor=13)
    assert ht.harmonics == (3, 9, 11, 13)


def test_an_id_freed_in_another_branch_does_not_jump_the_queue():
    """``(2, (3, (5, 7)))``: leaves 2, 15, 21. Prune the 2 (a different branch),
    then append 11 under the 3: the 3-branch reads 5, 7, 11, so the leaves are
    3*5 = 15, 3*7 = 21, 3*11 = 33."""
    ht = HarmonicTree(1, (2, (3, (5, 7))))
    two, three = ht.successors(ht.root)
    ht.prune(two)
    ht.add_child(three, factor=11)
    assert ht.harmonics == (15, 21, 33)


# --- add_subtree after a removal ------------------------------------------

def test_add_subtree_keeps_the_appended_branch_last():
    """3, 7, then a branch 11 -> 13 appended: its leaf is 1*11*13 = 143,
    so harmonics are (3, 7, 143)."""
    ht = _three_then_seven()
    ht.add_subtree(ht.root, HarmonicTree(11, (13,)))
    assert ht.harmonics == (3, 7, 143)


def test_add_subtree_returns_the_node_that_holds_the_donor_root():
    """The returned id names the 11, and it is the root's last child."""
    ht = _three_then_seven()
    r = ht.add_subtree(ht.root, HarmonicTree(11, (13,)))
    assert ht[r]['factor'] == 11
    assert r == ht.successors(ht.root)[-1]


# --- ids stay put: appending moves no existing node (review round 1, D1) ---
#
# A first fix put the new child last by moving CONTENT: each sibling after
# the recycled slot slid one slot left. The order came out right, but an id
# the caller had kept -- for a sibling, or the one the previous add_child
# returned -- then named a different node, and building on it changed the
# chord. These tests pin the other half of "append": every node that existed
# before the call keeps its id.

def test_two_add_child_calls_return_two_ids_that_keep_their_content():
    """(3, 5, 7, 9), prune 5 and 7, append 11 then 13, then put a 3 under the
    11 using the id add_child returned for it. The tree the composer wrote is
    (1 (3 9 (11 (3)) 13)), so the leaves are 3, 9, 11*3 = 33, 13."""
    ht = HarmonicTree(1, (3, 5, 7, 9))
    five, seven = ht.leaf_nodes[1], ht.leaf_nodes[2]
    ht.prune(five)
    ht.prune(seven)
    eleven = ht.add_child(ht.root, factor=11)
    thirteen = ht.add_child(ht.root, factor=13)
    assert eleven != thirteen
    assert ht[eleven]['factor'] == 11
    assert ht[thirteen]['factor'] == 13
    ht.add_child(eleven, factor=3)
    assert ht.harmonics == (3, 9, 33, 13)


def test_an_id_kept_for_a_sibling_still_names_it_after_add_child():
    """The 7's id, read before the edit, still names the 7 afterwards."""
    ht = HarmonicTree(1, (3, 5, 7))
    seven = ht.leaf_nodes[2]
    ht.prune(ht.leaf_nodes[1])
    ht.add_child(ht.root, factor=11)
    assert ht[seven]['factor'] == 7
    assert ht.harmonics == (3, 7, 11)


def test_add_child_after_a_removal_announces_no_relocation():
    """No node moves, so the relocation seam has nothing to announce -- and
    the 11 is still last."""
    ht = _three_then_seven()
    heard = []
    ht.set_id_state_observer(heard.append)
    ht.add_child(ht.root, factor=11)
    assert heard == []
    assert ht.harmonics == (3, 7, 11)


def test_two_add_subtree_calls_return_two_ids_that_keep_their_content():
    """The add_child case through add_subtree, with one-node donors 11 and 13
    after pruning 5 and 7 from (3, 5, 7, 9): leaves 3, 9, 11, 13."""
    ht = HarmonicTree(1, (3, 5, 7, 9))
    five, seven = ht.leaf_nodes[1], ht.leaf_nodes[2]
    ht.prune(five)
    ht.prune(seven)
    eleven = ht.add_subtree(ht.root, HarmonicTree(11, ()))
    thirteen = ht.add_subtree(ht.root, HarmonicTree(13, ()))
    assert eleven != thirteen
    assert ht[eleven]['factor'] == 11
    assert ht[thirteen]['factor'] == 13
    assert ht.harmonics == (3, 9, 11, 13)


def test_an_id_kept_for_a_sibling_still_names_it_after_add_subtree():
    """The 7's id still names the 7 after a branch 11 -> 13 is appended;
    leaves 3, 7, 11*13 = 143."""
    ht = HarmonicTree(1, (3, 5, 7))
    seven = ht.leaf_nodes[2]
    ht.prune(ht.leaf_nodes[1])
    ht.add_subtree(ht.root, HarmonicTree(11, (13,)))
    assert ht[seven]['factor'] == 7
    assert ht.harmonics == (3, 7, 143)


# --- guard: nothing moves when nothing was freed ---------------------------

def test_without_a_removal_add_child_moves_nothing():
    """GUARD, not evidence of the fix (green before and after): on a tree that
    never lost a node the fresh id is already last, so no id changes meaning
    and no relocation is announced."""
    ht = HarmonicTree(1, (3, 5))
    before = {n: ht[n]['factor'] for n in ht.nodes}
    heard = []
    ht.set_id_state_observer(heard.append)
    new = ht.add_child(ht.root, factor=7)
    assert new == 3
    assert {n: ht[n]['factor'] for n in before} == before
    assert heard == []
    assert ht.harmonics == (3, 5, 7)


def test_a_refused_add_child_leaves_later_ids_as_they_would_have_been():
    """GUARD (green on the round-1 code too; red if the refusal path frees
    the new id without putting the skipped ids back behind it). A refused
    call leaves the tree as it found it, free list included, so the ids
    later edits get match a twin tree that never saw the refused call."""
    def pruned():
        ht = HarmonicTree(1, (3, 5, 7, 9))
        five, seven = ht.leaf_nodes[1], ht.leaf_nodes[2]
        ht.prune(five)
        ht.prune(seven)
        return ht

    refused, twin = pruned(), pruned()
    try:
        refused.add_child(refused.root, label=11)
    except ValueError:
        pass
    else:
        raise AssertionError("HarmonicTree.add_child accepted 'label'")
    assert sorted(refused.nodes) == sorted(twin.nodes)
    for ht in (refused, twin):
        three = ht.leaf_nodes[0]
        ht.add_child(three, factor=5)
        ht.add_child(ht.root, factor=11)
    assert refused.group == twin.group
    assert sorted(refused.nodes) == sorted(twin.nodes)
    assert refused.harmonics == twin.harmonics == (15, 9, 11)
