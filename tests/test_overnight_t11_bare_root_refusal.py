"""RT-26 under provisional ruling ON-6: no removal verb may strip a RhythmTree
to a bare root.

The state being refused: a ``4/4`` root with no children reports
``leaf_nodes == (root,)`` and ``durations == (4,)`` -- one event four whole
notes long, which is neither a rhythm nor a rest. R19 already refuses it at
the constructor (``subdivisions=()`` raises) and :meth:`RhythmTree.extract`
refuses to reach it; ON-6 closes the four older verbs that still could:
``prune``, ``remove_subtree``, ``prune_leaves`` and ``prune_to_depth``.

Every expected value below comes from the ruling or from a hand
calculation, never from running the changed code:

* the refusal itself, its ``ValueError`` type and its wording (ON-6 parts 1
  and 3: the message opens with extract's clause and names make_rest on the
  LEAVES as the remedy);
* "change nothing": the tree after a refused call equals the tree before it;
* ``CompositionalUnit.prune``/``remove_subtree`` run the check BEFORE their
  slur, envelope and Bind-memo invalidations (ON-6 part 2);
* the boundary: an interior only-child pruned promotes its children (so the
  root keeps children), a group emptied BELOW the root stays legal, and a
  plain topos ``Tree`` is unchanged (ON-6 part 4).

RT-26 and Q11 stay OPEN until Ryan ratifies ON-6.
"""
import re
import warnings
from fractions import Fraction

import pytest

from klotho.chronos import RhythmTree as RT
from klotho.dynatos import Envelope
from klotho.thetos import Bind, CompositionalUnit as UC
from klotho.topos.graphs.trees import Tree


EXTRACT_CLAUSE = 'would leave a tree with nothing in it, which is not a rhythm'


def _snapshot(rt):
    """Everything a refused call must leave as it was."""
    return (rt.group, tuple(rt.nodes), tuple(rt.edges), rt.leaf_nodes,
            rt.durations)


def _only_leaf():
    """4/4 (1): the root's only child is a leaf."""
    return RT(meas='4/4', subdivisions=(1,))


def _only_group():
    """4/4 ((1 (1 1))): the root's only child is a group of two leaves."""
    return RT(meas='4/4', subdivisions=((1, (1, 1)),))


def _the_child(rt):
    (child,) = rt.successors(rt.root)
    return child


# ---------------------------------------------------------------------------
# ON-6 part 1 -- the four verbs refuse on RhythmTree
# ---------------------------------------------------------------------------

class TestEachVerbRefusesToStripTheRoot:

    def test_remove_subtree_of_the_roots_only_child_raises(self):
        rt = _only_group()
        with pytest.raises(ValueError):
            rt.remove_subtree(_the_child(rt))

    def test_remove_subtree_of_the_last_of_four_beats_raises(self):
        """The row's own scenario: remove every leaf of a 4/4 bar."""
        rt = RT(meas='4/4', subdivisions=(1, 1, 1, 1))
        leaves = list(rt.leaf_nodes)
        for leaf in leaves[:-1]:
            rt.remove_subtree(leaf)
        with pytest.raises(ValueError):
            rt.remove_subtree(leaves[-1])

    def test_prune_of_the_roots_only_child_leaf_raises(self):
        rt = _only_leaf()
        with pytest.raises(ValueError):
            rt.prune(_the_child(rt))

    def test_prune_leaves_by_the_trees_height_raises(self):
        # height of 4/4 ((1 (1 1))) is 2: pass 1 takes the two leaves,
        # pass 2 takes the group they left behind.
        rt = _only_group()
        with pytest.raises(ValueError):
            rt.prune_leaves(2)

    def test_prune_leaves_by_more_than_the_height_raises(self):
        rt = RT(meas='4/4', subdivisions=(1, 1, 1, 1))     # height 1
        with pytest.raises(ValueError):
            rt.prune_leaves(3)

    def test_prune_to_depth_zero_raises(self):
        rt = RT(meas='4/4', subdivisions=(1, 1, 1, 1))
        with pytest.raises(ValueError):
            rt.prune_to_depth(0)


REFUSED_CALLS = [
    pytest.param(_only_group, lambda rt: rt.remove_subtree(_the_child(rt)),
                 id='remove_subtree'),
    pytest.param(_only_leaf, lambda rt: rt.prune(_the_child(rt)), id='prune'),
    pytest.param(_only_group, lambda rt: rt.prune_leaves(2), id='prune_leaves'),
    pytest.param(_only_group, lambda rt: rt.prune_to_depth(0),
                 id='prune_to_depth'),
]


class TestARefusedCallChangesNothing:

    @pytest.mark.parametrize('build, call', REFUSED_CALLS)
    def test_the_tree_is_exactly_as_it_was(self, build, call):
        rt = build()
        before = _snapshot(rt)
        with pytest.raises(ValueError):
            call(rt)
        assert _snapshot(rt) == before

    def test_the_bar_still_sounds_its_one_beat(self):
        """Hand value: 4/4 (1) is one event the length of the bar."""
        rt = _only_leaf()
        with pytest.raises(ValueError):
            rt.prune(_the_child(rt))
        assert rt.durations == (Fraction(1),)
        assert rt.leaf_nodes != (rt.root,)


class TestTheMessage:

    @pytest.mark.parametrize('build, call', REFUSED_CALLS)
    def test_it_opens_with_extracts_clause(self, build, call):
        rt = build()
        with pytest.raises(ValueError, match=re.escape(EXTRACT_CLAUSE)):
            call(rt)

    @pytest.mark.parametrize('build, call', REFUSED_CALLS)
    def test_it_names_make_rest_on_the_leaves(self, build, call):
        rt = build()
        with pytest.raises(ValueError) as info:
            call(rt)
        message = str(info.value)
        assert re.search(r'make_rest\b.*\bLEAVES\b', message), message

    @pytest.mark.parametrize('build, call', REFUSED_CALLS)
    def test_it_names_keeping_one_child_as_the_whole_bar_rest(self, build, call):
        rt = build()
        with pytest.raises(ValueError) as info:
            call(rt)
        assert 'whole-bar rest' in str(info.value)

    def test_extracts_own_refusal_gains_the_same_pointer(self):
        rt = RT(meas='4/4', subdivisions=(1, 1))
        with pytest.raises(ValueError) as info:
            rt.extract([0, 1])
        message = str(info.value)
        assert EXTRACT_CLAUSE in message
        assert re.search(r'make_rest\b.*\bLEAVES\b', message), message


# ---------------------------------------------------------------------------
# ON-6 part 4 and the edges of part 1 -- what stays legal
# ---------------------------------------------------------------------------

class TestWhatStaysLegal:

    def test_pruning_an_interior_only_child_promotes_its_children(self):
        """prune promotes, so the root keeps two children: (4 (1 1))."""
        rt = _only_group()
        rt.prune(_the_child(rt))
        assert rt.durations == (Fraction(1, 2), Fraction(1, 2))

    def test_removing_all_but_one_child_is_allowed(self):
        rt = RT(meas='4/4', subdivisions=(1, 1, 1, 1))
        for leaf in list(rt.leaf_nodes)[:-1]:
            rt.remove_subtree(leaf)
        assert rt.durations == (Fraction(1),)

    def test_prune_leaves_below_the_height_is_allowed(self):
        rt = _only_group()                       # height 2
        rt.prune_leaves(1)
        assert rt.durations == (Fraction(1),)    # the group is now the leaf

    def test_prune_to_depth_one_is_allowed(self):
        rt = _only_group()
        rt.prune_to_depth(1)
        assert rt.durations == (Fraction(1),)

    def test_prune_leaves_zero_is_still_a_no_op(self):
        rt = _only_leaf()
        before = _snapshot(rt)
        rt.prune_leaves(0)
        assert _snapshot(rt) == before

    def test_negative_arguments_keep_their_own_errors(self):
        rt = _only_leaf()
        with pytest.raises(ValueError, match='non-negative'):
            rt.prune_leaves(-1)
        with pytest.raises(ValueError, match='non-negative'):
            rt.prune_to_depth(-1)

    def test_emptying_a_group_below_the_root_is_not_refused(self):
        """R19's scope is the top level: (4 (1 (1 (1)) 1)) may lose the
        nested group's only leaf. What that group then evaluates to is
        F19's evaluator line (task T11b), not this ruling."""
        rt = RT(meas='4/4', subdivisions=(1, (1, (1,)), 1))
        (group,) = [n for n in rt.successors(rt.root) if rt.successors(n)]
        (inner,) = rt.successors(group)
        rt.remove_subtree(inner)
        assert group in rt.nodes and not rt.successors(group)

    def test_a_plain_topos_tree_can_still_lose_its_last_child(self):
        tree = Tree(0, (1,))
        (child,) = tree.successors(tree.root)
        tree.remove_subtree(child)
        assert list(tree.nodes) == [tree.root]


# ---------------------------------------------------------------------------
# The CompositionalTree raw path (uc._rt) and ON-6 part 2 (uc.<verb>)
# ---------------------------------------------------------------------------

class _Counter:
    """A Bind callable whose draws are 1.0, 2.0, ... -- n counts the calls."""

    def __init__(self):
        self.n = 0

    def __call__(self, ctx):
        self.n += 1
        return float(self.n)


def _dressed_unit():
    """4/4 ((1 (1 1 1))): the root's only child is a group of three leaves,
    carrying a slur, a control envelope and a memoized Bind draw."""
    uc = UC(tempus='4/4', prolatio=((1, (1, 1, 1)),), beat='1/4', bpm=60,
            pfields={'amp': 0.1, 'pan': 0.0})
    leaves = list(uc._rt.leaf_nodes)
    uc.apply_slur(node=leaves)
    uc.apply_envelope(Envelope([0.0, 1.0], times=[2.0]), 'pan',
                      node=leaves, control=True)
    counter = _Counter()
    uc.set_pfields(uc._rt.root, amp=Bind(counter))
    _ = uc.events                          # resolve, so there is a draw
    assert uc._slur_specs and uc._control_envelopes and uc._bind_memo, (
        'the fixture must carry all three overlays, or this checks nothing')
    return uc, counter


def _overlays(uc):
    return (repr(uc._slur_specs), repr(uc._control_envelopes),
            dict(uc._bind_memo))


UNIT_REFUSALS = [
    pytest.param(lambda uc: uc.remove_subtree(_the_child(uc._rt)),
                 id='uc.remove_subtree'),
    pytest.param(lambda uc: uc._rt.remove_subtree(_the_child(uc._rt)),
                 id='uc._rt.remove_subtree'),
    pytest.param(lambda uc: uc._rt.prune_leaves(2), id='uc._rt.prune_leaves'),
    pytest.param(lambda uc: uc._rt.prune_to_depth(0),
                 id='uc._rt.prune_to_depth'),
]


class TestAUnitRefusesAndKeepsItsOverlays:

    @pytest.mark.parametrize('call', UNIT_REFUSALS)
    def test_the_call_raises(self, call):
        uc, _ = _dressed_unit()
        with pytest.raises(ValueError, match=re.escape(EXTRACT_CLAUSE)):
            call(uc)

    @pytest.mark.parametrize('call', UNIT_REFUSALS)
    def test_slurs_envelopes_and_memo_are_untouched(self, call):
        uc, _ = _dressed_unit()
        before = _overlays(uc)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            with pytest.raises(ValueError):
                call(uc)
        assert _overlays(uc) == before

    @pytest.mark.parametrize('call', UNIT_REFUSALS)
    def test_the_next_read_does_not_re_roll_the_draw(self, call):
        """ON-6 part 2, measured: an RT-only guard wiped ``_bind_memo`` on
        the refused call, so the next read drew again."""
        uc, counter = _dressed_unit()
        amps = list(uc.events['amp'])
        calls = counter.n
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            with pytest.raises(ValueError):
                call(uc)
        assert list(uc.events['amp']) == amps
        assert counter.n == calls

    def test_uc_prune_of_its_only_leaf_raises_and_keeps_the_draw(self):
        uc = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=60)
        counter = _Counter()
        uc.set_pfields(uc._rt.root, amp=Bind(counter))
        amps = list(uc.events['amp'])
        memo = dict(uc._bind_memo)
        calls = counter.n
        with pytest.raises(ValueError, match=re.escape(EXTRACT_CLAUSE)):
            uc.prune(_the_child(uc._rt))
        assert dict(uc._bind_memo) == memo
        assert list(uc.events['amp']) == amps
        assert counter.n == calls
