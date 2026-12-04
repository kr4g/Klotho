"""F19 / docket RT-30: a node with no children at the START of an evaluation
takes its own duration, not that duration times its own proportion.

``RhythmTree._evaluate`` re-evaluates from a scope node. When that node has
no children it is the leaf surface, and its duration is already fixed by its
parent: the root's is ``meas * span``, a nested node's is the share its
parent gave it. The evaluator multiplied that duration by the node's own
proportion a second time, so a node whose proportion was not 1 was inflated
by it:

* a nested group emptied by ``remove_subtree``/``prune`` (scope = the
  emptied group) -- ``(4 (1 (2 (1 1 1)) 1))`` read ``(1/4, 1, 1/4)``, a bar
  of 3/2 whose last note sounds past the barline;
* a bare root (proportion ``numerator * span``) -- ``4/4`` read ``(4,)``;
* a leaf given a childless donor by ``graft_subtree(mode='adopt')``.

R19 refuses an empty ``subdivisions`` at the constructor and ruling ON-6
refuses the removal verbs that would strip the root, so the bare root is
reached here through the base-class ``Tree.prune_to_depth``, which bypasses
the RhythmTree refusal but still runs the real layer hook. The nested group
is legal under R19's top-level scope and reachable through the public verbs.

Every expected value is a hand calculation from the proportions (a 4/4 bar
is one whole note; a child's share is its proportion over the sum of its
siblings' proportions), never a reading of the code under test.
"""
from fractions import Fraction as F

import pytest

from klotho.chronos import RhythmTree as RT, TemporalUnit as UT
from klotho.thetos import CompositionalUnit as UC
from klotho.topos.graphs.trees import Tree


def _only_group(tree):
    (group,) = [n for n in tree.successors(tree.root) if tree.successors(n)]
    return group


def _empty_the_group(tree, verb):
    group = _only_group(tree)
    for child in list(tree.successors(group)):
        getattr(tree, verb)(child)
    assert not tree.successors(group)
    return group


# ---------------------------------------------------------------------------
# A nested group emptied below the root (ON-6 part 5 / strongest objection)
# ---------------------------------------------------------------------------

class TestEmptiedNestedGroup:
    """(4 (1 (2 (1 1 1)) 1)) with node 2's children removed is (4 (1 2 1)):
    proportions 1, 2, 1 over a sum of 4 in a one-whole-note bar give
    1/4, 1/2, 1/4, with onsets 0, 1/4, 3/4."""

    @pytest.mark.parametrize('verb', ['remove_subtree', 'prune'])
    def test_durations_are_the_hand_values(self, verb):
        rt = RT(meas='4/4', subdivisions=(1, (2, (1, 1, 1)), 1))
        _empty_the_group(rt, verb)
        assert rt.durations == (F(1, 4), F(1, 2), F(1, 4))

    @pytest.mark.parametrize('verb', ['remove_subtree', 'prune'])
    def test_onsets_are_the_hand_values(self, verb):
        rt = RT(meas='4/4', subdivisions=(1, (2, (1, 1, 1)), 1))
        _empty_the_group(rt, verb)
        assert rt.onsets == (F(0), F(1, 4), F(3, 4))

    def test_the_bar_still_sums_to_one_whole_note(self):
        rt = RT(meas='4/4', subdivisions=(1, (2, (1, 1, 1)), 1))
        _empty_the_group(rt, 'remove_subtree')
        assert sum(abs(d) for d in rt.durations) == F(1)

    def test_equals_the_same_tree_built_fresh(self):
        """The constructor evaluates the group as a child of the root, a
        path the start-of-evaluation branch never takes."""
        rt = RT(meas='4/4', subdivisions=(1, (2, (1, 1, 1)), 1))
        _empty_the_group(rt, 'remove_subtree')
        fresh = RT(meas='4/4', subdivisions=(1, 2, 1))
        assert rt.subdivisions == fresh.subdivisions == (1, 2, 1)
        assert rt.durations == fresh.durations

    def test_second_shape_durations(self):
        """(4 (1 (3 (1 1)) 2 2)) emptied is (4 (1 3 2 2)): sum 8, so
        1/8, 3/8, 2/8, 2/8."""
        rt = RT(meas='4/4', subdivisions=(1, (3, (1, 1)), 2, 2))
        _empty_the_group(rt, 'remove_subtree')
        assert rt.durations == (F(1, 8), F(3, 8), F(1, 4), F(1, 4))

    def test_second_shape_onsets(self):
        rt = RT(meas='4/4', subdivisions=(1, (3, (1, 1)), 2, 2))
        _empty_the_group(rt, 'remove_subtree')
        assert rt.onsets == (F(0), F(1, 8), F(1, 2), F(3, 4))


class TestEmptiedNestedGroupThroughTheUnits:
    """beat 1/4 at 60 bpm: a quarter note is one second, so 1/4, 1/2, 1/4
    of a 4/4 bar last 1, 2, 1 seconds and start at 0, 1, 3."""

    def test_temporal_unit_event_starts(self):
        ut = UT(tempus='4/4', prolatio=(1, (2, (1, 1, 1)), 1),
                beat='1/4', bpm=60)
        _empty_the_group(ut._rt, 'remove_subtree')
        assert list(ut.events['start']) == [0.0, 1.0, 3.0]

    def test_temporal_unit_event_durations(self):
        ut = UT(tempus='4/4', prolatio=(1, (2, (1, 1, 1)), 1),
                beat='1/4', bpm=60)
        _empty_the_group(ut._rt, 'remove_subtree')
        assert list(ut.events['duration']) == [1.0, 2.0, 1.0]

    def test_temporal_unit_last_event_ends_with_the_unit(self):
        """The unit reports 4 seconds; its events must not run past that."""
        ut = UT(tempus='4/4', prolatio=(1, (2, (1, 1, 1)), 1),
                beat='1/4', bpm=60)
        _empty_the_group(ut._rt, 'remove_subtree')
        assert ut.duration == 4.0
        assert float(ut.events['end'].iloc[-1]) == 4.0

    def test_compositional_unit_event_starts(self):
        uc = UC(tempus='4/4', prolatio=(1, (2, (1, 1, 1)), 1),
                beat='1/4', bpm=60)
        group = _only_group(uc._rt)  # the unit's public verb, below
        for child in list(uc._rt.successors(group)):
            uc.remove_subtree(child)
        assert list(uc.events['start']) == [0.0, 1.0, 3.0]


# ---------------------------------------------------------------------------
# A leaf at the start of an evaluation (graft_subtree mode='adopt')
# ---------------------------------------------------------------------------

class TestLeafAtTheStartOfAnEvaluation:
    """Adopting a childless donor adds nothing and scopes the re-evaluation
    to the target leaf. (3 1 1 1) in 4/4 is 3/6, 1/6, 1/6, 1/6."""

    def test_a_sounding_leaf_keeps_its_duration(self):
        rt = RT(meas='4/4', subdivisions=(3, 1, 1, 1))
        rt.graft_subtree(rt.leaf_nodes[0], Tree(1, ()), mode='adopt')
        assert rt.durations == (F(1, 2), F(1, 6), F(1, 6), F(1, 6))

    def test_a_rest_keeps_its_duration_and_its_sign(self):
        """A rest's metric_duration is negative: -3 of a sum of 6 is -1/2."""
        rt = RT(meas='4/4', subdivisions=(-3, 1, 1, 1))
        rt.graft_subtree(rt.leaf_nodes[0], Tree(1, ()), mode='adopt')
        assert rt.durations == (F(-1, 2), F(1, 6), F(1, 6), F(1, 6))


# ---------------------------------------------------------------------------
# The bare root (RT-30's own case), reached past the R19/ON-6 refusals
# ---------------------------------------------------------------------------

def _bare_root(meas, span):
    rt = RT(span=span, meas=meas, subdivisions=(1, 1))
    Tree.prune_to_depth(rt, 0)  # base-class verb: bypasses ON-6, runs the hook
    assert list(rt.nodes) == [rt.root]
    return rt


class TestBareRootTakesTheTempus:
    """RT-30's table: the one event of a leafless root lasts the Tempus,
    meas x span -- 4/4 -> 1, 3/4 -> 3/4, 6/8 -> 3/4, 7/8 -> 7/8, and 4/4 at
    span 2 and 3 -> 2 and 3. It used to read numerator x span times that."""

    @pytest.mark.parametrize('meas, span, expected', [
        ('4/4', 1, F(1)),
        ('3/4', 1, F(3, 4)),
        ('6/8', 1, F(3, 4)),
        ('7/8', 1, F(7, 8)),
        ('4/4', 2, F(2)),
        ('4/4', 3, F(3)),
    ])
    def test_durations(self, meas, span, expected):
        assert _bare_root(meas, span).durations == (expected,)

    def test_a_leafless_root_unit_runs_as_long_as_it_reports(self):
        """6/8 is three quarter notes; at beat 1/4, 60 bpm that is 3 s. The
        unit's one event must last those 3 s, not 6 x 3 = 18 s (the claim
        the TemporalUnit refusal message used to make)."""
        ut = UT(tempus='6/8', prolatio=(1, 1), beat='1/4', bpm=60)
        Tree.prune_to_depth(ut._rt, 0)  # bypasses ON-6, runs the hook
        assert ut.duration == 3.0
        assert list(ut.events['start']) == [0.0]
        assert list(ut.events['duration']) == [3.0]
