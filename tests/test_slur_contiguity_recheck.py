"""SLUR-A2 (contract row F20): ``move_subtree`` must not admit a never-slurred note.

F20's contract check runs THIS file by name. Its behaviour statement is that
the naive heal keeps the contiguity re-check -- a slur across a discontinuity
is still refused. The row scenario below is that statement measured: the move
leaves a never-slurred note between slurred ones, and the arc must split there.

The row's own scenario: a slur over ``[a, m1, m2, d]`` where ``m1, m2`` sit
under an interior node ``M``, and ``move_subtree(M, f)`` carries them far
away. The contiguity re-check (``_contiguous_slur_segments``) is live and is
not what failed. What failed is the other direction: the heal ADMITTED a note
the composer never slurred. The note between the arc's members after the move
is not new and was not moved -- the move merely left it there -- yet the
grown-inside pass took it in, because every other leaf under its parent was
covered. The composer hears a legato over a note they did not slur, and the
project's authorability oracle (``slur_contract_violations``) reports nothing,
because a widened arc is still contiguous and ordered.

Every expected value below is derived by hand from the tree layout and from
the rules ``apply_slur`` states, never from running the heal:

* ``prolatio=(1, (1, (1, 1)), 1, 1, 1)`` numbers depth-first: root 0, leaf 1,
  interior 2 holding leaves 3 and 4, then leaves 5, 6, 7. The slur is
  ``(1, 3, 4, 5)`` -- four adjacent notes -- and 6 is never slurred.
* ``move_subtree(2, 7)`` re-parents 2 under leaf 7, which becomes interior,
  so the leaf order becomes ``(1, 5, 6, 3, 4)``.
* The four slurred notes are now two adjacent pairs, ``(1, 5)`` and
  ``(3, 4)``, with the never-slurred 6 between them. A slur breaks where the
  composer did not draw it, so the arc partitions into those two runs. The
  first run keeps the id ``apply_slur`` returned; the fragment mints the next
  id (``_reshape_slur``: "only genuine fragments mint").
"""
import math
import random
import warnings

import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.composition.compositional import CompositionalTree


PROLATIO = (1, (1, (1, 1)), 1, 1, 1)
SLURRED = (1, 3, 4, 5)
NEVER_SLURRED = 6


def _row_scenario():
    uc = UC(tempus='4/4', prolatio=PROLATIO, beat='1/4', bpm=60,
            pfields={'amp': 0.1})
    # preconditions: the hand derivation above depends on this numbering
    assert tuple(uc._rt.leaf_nodes) == (1, 3, 4, 5, 6, 7)
    assert uc._rt.parent(3) == 2 and uc._rt.parent(4) == 2
    slur_id = uc.apply_slur(node=list(SLURRED))
    assert slur_id == 0
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        uc._rt.move_subtree(2, 7)
    assert tuple(uc._rt.leaf_nodes) == (1, 5, 6, 3, 4), (
        'precondition: the move reorders the leaves as derived by hand')
    return uc


def _slurred_events(uc):
    events = uc.events
    assert '_slur_id' in events.columns
    return events


class TestTheRowScenario:

    def test_the_never_slurred_note_is_in_no_stored_arc(self):
        uc = _row_scenario()
        holders = [sid for sid, spec in uc._slur_specs.items()
                   if NEVER_SLURRED in spec['leaf_set']]
        assert holders == [], (
            f'node {NEVER_SLURRED} was never slurred, yet slur(s) {holders} '
            f'now cover it: {uc._slur_specs}')

    def test_the_never_slurred_note_carries_no_slur_at_the_lowering_surface(self):
        events = _slurred_events(_row_scenario())
        row = events[events['node_id'] == NEVER_SLURRED].iloc[0]
        assert isinstance(row['_slur_id'], float) and math.isnan(row['_slur_id']), (
            f'the lowered event for node {NEVER_SLURRED} carries _slur_id '
            f'{row["_slur_id"]}: a legato over a note the composer did not slur')

    def test_the_arc_partitions_into_the_two_runs_the_composer_slurred(self):
        uc = _row_scenario()
        specs = {sid: tuple(spec['leaf_nodes'])
                 for sid, spec in uc._slur_specs.items()}
        assert specs == {0: (1, 5), 1: (3, 4)}

    def test_each_arc_starts_and_ends_on_its_own_notes(self):
        events = _slurred_events(_row_scenario())
        heads = sorted(int(n) for n in
                       events.loc[events['_slur_start'] == 1, 'node_id'])
        tails = sorted(int(n) for n in
                       events.loc[events['_slur_end'] == 1, 'node_id'])
        assert heads == [1, 3], f'arc heads landed on {heads}'
        assert tails == [4, 5], f'arc tails landed on {tails}'


# --------------------------------------------------------------------------
# The admission oracle, over many moves
# --------------------------------------------------------------------------

def _admitted_outsiders(uc, before_leaves, before_members, carried):
    """Members the composer never slurred that the move never placed.

    Independent of the heal. A member after the edit is legitimate when it
    was slurred before, when the move carried it (moved-in music joins the
    arc, Ryan 2026-08-30), or when it is new to the leaf surface. A leaf that
    was already sounding, was in no arc, and that the move did not carry is a
    note the composer looked at and did not select.
    """
    after = {n for spec in uc._slur_specs.values() for n in spec['leaf_nodes']}
    return sorted(n for n in after
                  if n in before_leaves and n not in before_members
                  and n not in carried)


def _random_prolatio(rng):
    def group(depth):
        if depth >= 2 or rng.random() < 0.55:
            return 1
        return (1, tuple(group(depth + 1) for _ in range(rng.randint(1, 3))))
    return tuple(group(0) for _ in range(rng.randint(3, 6)))


def test_no_move_admits_a_note_the_composer_never_slurred():
    """A property over seeded random trees, slurs and moves."""
    rng = random.Random(20261203)
    failures, cases = [], 0
    for _ in range(400):
        prolatio = _random_prolatio(rng)
        uc = UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60)
        leaves = list(uc._rt.leaf_nodes)
        if len(leaves) < 3:
            continue
        start = rng.randrange(0, len(leaves) - 1)
        stop = rng.randrange(start + 2, len(leaves) + 1)
        uc.apply_slur(node=leaves[start:stop])

        root = uc._rt.root
        movable = [n for n in uc._rt.nodes if n != root]
        node = rng.choice(movable)
        targets = [p for p in uc._rt.nodes
                   if p != node and p not in uc._rt.descendants(node)
                   and p != uc._rt.parent(node)]
        if not targets:
            continue
        new_parent = rng.choice(targets)

        before_leaves = set(uc._rt.leaf_nodes)
        before_members = {n for spec in uc._slur_specs.values()
                          for n in spec['leaf_nodes']}
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            uc._rt.move_subtree(node, new_parent)
        carried = set(uc._rt.subtree_leaves(node))
        cases += 1
        outsiders = _admitted_outsiders(uc, before_leaves, before_members,
                                        carried)
        if outsiders:
            failures.append((prolatio, tuple(leaves[start:stop]), node,
                             new_parent, outsiders))
    assert cases >= 200, f'only {cases} moves exercised'
    assert failures == [], (
        f'{len(failures)} of {cases} moves admitted a never-slurred, '
        f'never-moved note; first: {failures[:3]}')


# --------------------------------------------------------------------------
# A tie tail that was under the arc (review round 1, defect 1)
# --------------------------------------------------------------------------
#
# A tie group is ONE note (R15: "groups atomic, selections snap to heads").
# So whether a note may arrive inside an arc is decided for the note, at its
# head -- never leaf by leaf, which can give the head of a group one answer and
# its tail another. Each expected value is derived by hand from the layout:
#
# * The two re-heading scenarios move a slurred note out of a parent it was
#   the only child of. That parent becomes a leaf where the note was, and the
#   tail that stays behind is now tied to it. The new note sounds exactly where
#   the slurred note did: its head is new to the leaf surface and its tail was
#   under the arc. Nothing in it is a note the composer saw and left out, so
#   the arc stays whole across it.
# * The smuggling scenario re-heads a slurred tail onto a note the composer
#   left OUT. The tail is now part of that note's sound, the head decides, and
#   the note splits the arc.

def _tied_unit(prolatio, tied, selection, expected_leaves, expected_spec):
    uc = UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60,
            pfields={'amp': 0.1})
    assert tuple(uc._rt.leaf_nodes) == expected_leaves, (
        'precondition: the hand derivation depends on this numbering')
    uc._rt.set_node_data(tied, tied=True)
    assert uc.apply_slur(node=list(selection)) == 0
    assert {k: tuple(v['leaf_nodes']) for k, v in uc._slur_specs.items()} == {
        0: expected_spec}, 'precondition: apply_slur snaps the tail to its head'
    return uc


def _move(uc, node, new_parent):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        uc._rt.move_subtree(node, new_parent)
    return [str(w.message) for w in caught]


def _specs(uc):
    return {k: tuple(v['leaf_nodes']) for k, v in uc._slur_specs.items()}


class TestATieTailUnderTheArc:

    def test_a_reheaded_tail_keeps_an_unmoved_slurred_note_under_the_arc(self):
        # root 0; leaf 1; node 2 holds leaf 3; node 4 holds leaves 5, 6, 7.
        # 5 is tied to 3. The composer slurs 1, 3~5, 6, 7 -> heads (1, 3, 6, 7).
        uc = _tied_unit((1, (1, (1,)), (1, (1, 1, 1))), 5, (1, 3, 5, 6, 7),
                        (1, 3, 5, 6, 7), (1, 3, 6, 7))
        # 3 goes into 6's place; 2, left childless, sounds where 3 was, and 5
        # is now its tail: 1, 2~5, 3, 7.
        messages = _move(uc, 3, 6)
        assert tuple(uc._rt.leaf_nodes) == (1, 2, 5, 3, 7)
        assert [g for g in uc._rt.tie_groups if len(g) > 1] == [(2, 5)]
        # note 1 was selected and never moved: it keeps its legato
        assert _specs(uc) == {0: (1, 2, 3, 7)}, _specs(uc)
        assert not [m for m in messages if 'Slur removed' in m]

    def test_a_reheaded_tail_does_not_delete_the_slur(self):
        # root 0; leaf 1; node 2 holds leaf 3; node 4 holds leaves 5, 6.
        # 5 is tied to 3. The composer slurs 3~5, 6 -> heads (3, 6).
        uc = _tied_unit((1, (1, (1,)), (1, (1, 1))), 5, (3, 5, 6),
                        (1, 3, 5, 6), (3, 6))
        # 3 goes into 1's place; 2, left childless, sounds where 3 was, with
        # 5 as its tail: 3, 2~5, 6.
        messages = _move(uc, 3, 1)
        assert tuple(uc._rt.leaf_nodes) == (3, 2, 5, 6)
        assert [g for g in uc._rt.tie_groups if len(g) > 1] == [(2, 5)]
        assert _specs(uc) == {0: (3, 2, 6)}, _specs(uc)
        assert not [m for m in messages if 'Slur removed' in m], messages

    def test_a_tail_never_smuggles_in_a_note_the_composer_left_out(self):
        # root 0; leaf 1; node 2 holds leaves 3, 4; node 5 holds leaves 6, 7.
        # 6 is tied to 4. The composer slurs 4~6, 7 -> heads (4, 7); 3 is
        # left out.
        uc = _tied_unit((1, (1, (1, 1)), (1, (1, 1))), 6, (4, 6, 7),
                        (1, 3, 4, 6, 7), (4, 7))
        # 4 goes into 1's place. 3 stays, and the tail 6 is now ITS tail:
        # 4, 3~6, 7. Between the slurred 4 and 7 sits a note whose head the
        # composer left out, so the arc splits into two single notes and
        # dissolves -- loudly.
        messages = _move(uc, 4, 1)
        assert tuple(uc._rt.leaf_nodes) == (4, 3, 6, 7)
        assert [g for g in uc._rt.tie_groups if len(g) > 1] == [(3, 6)]
        assert _specs(uc) == {}, _specs(uc)
        assert [m for m in messages if 'Slur removed' in m], messages


# --------------------------------------------------------------------------
# What apply_slur's Notes promise about a move (review round 2, defect 1)
# --------------------------------------------------------------------------
#
# The fix added a public sentence to ``apply_slur``: a note a move leaves
# between slurred notes splits the arc. That holds for every note the
# composer left out EXCEPT through a tie. A slurred note marked ``tied`` that
# sounds as its own attack (its tie has nothing to hold, e.g. after a rest)
# is an ordinary member. If an edit puts it directly after a note the arc
# does not cover, the tie now holds: the member becomes that note's
# continuation, and a tie group is one sound (R15, 07_TIES_CHARTER sect 8),
# so the arc takes that note in: the slur grows. That is the rule, for each of
# the four ways a tie can come about, and the Notes must say so.

def _apply_slur_notes():
    return ' '.join(UC.apply_slur.__doc__.split())


class TestTheNotesStateTheTieException:

    def test_the_notes_state_the_rule_and_its_four_doors(self):
        notes = _apply_slur_notes()
        # the claim the change made is still there ...
        assert 'carry two slurred notes past an unslurred one' in notes
        # ... and the exception to it is stated as the rule, for every door
        assert 'one exception, a tie: the slur grows' in notes, notes
        assert 'not yet ruled on' not in notes and 'open question' not in notes
        rule = notes[notes.index('one exception, a tie'):]
        for door in ('insert_child', 'move_subtree', 'make_sounding',
                     'marked ``tied`` where it stands'):
            assert door in rule, door

    def test_a_tied_member_carried_past_an_unslurred_note_takes_it_in(self):
        # prolatio (-1, (1, (1, 1)), 1, 1, 1): root 0, rest 1, node 2 holding
        # 3 and 4, then 5, 6, 7 -- the row's layout with a rest in front.
        # 3 is tied after a rest, so it sounds as an attack and is its own
        # head: the slur (3, 4, 5) stores three heads.
        uc = _tied_unit((-1, (1, (1, 1)), 1, 1, 1), 3, (3, 4, 5),
                        (1, 3, 4, 5, 6, 7), (3, 4, 5))
        # The row's move: 2 goes under 7, so the leaves read 1, 5, 6, 3, 4.
        # 3 now follows the sounding 6, so its tie holds: one sound 6~3.
        messages = _move(uc, 2, 7)
        assert tuple(uc._rt.leaf_nodes) == (1, 5, 6, 3, 4)
        assert [g for g in uc._rt.tie_groups if len(g) > 1] == [(6, 3)]
        # The arc holds 5, 6~3, 4 -- stored as the heads 5, 6, 4. Note 6 was
        # never slurred and never moved: the documented exception.
        assert _specs(uc) == {0: (5, 6, 4)}, _specs(uc)
        assert not [m for m in messages if 'Slur removed' in m], messages

    def test_a_note_inserted_before_a_tied_member_joins_the_arc(self):
        # Same layout and slur. A note inserted at root index 1 -- after the
        # rest, BEFORE the arc's first note -- is the note the tied 3 now
        # follows, so 3 becomes its continuation and the arc takes it in.
        uc = _tied_unit((-1, (1, (1, 1)), 1, 1, 1), 3, (3, 4, 5),
                        (1, 3, 4, 5, 6, 7), (3, 4, 5))
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            new = uc._rt.insert_child(0, 1, proportion=1)
        leaves = tuple(uc._rt.leaf_nodes)
        # the new note sits right after the rest (ids may be renumbered by
        # the insertion, so read them back rather than assume them)
        assert leaves.index(new) == 1
        groups = [g for g in uc._rt.tie_groups if len(g) > 1]
        assert len(groups) == 1 and groups[0][0] == new
        (spec,) = _specs(uc).values()
        assert spec[0] == new and len(spec) == 3, spec

    def test_a_rest_woken_before_a_tied_member_joins_the_arc(self):
        # Same layout and slur. The rest 1 stands in front of the tied 3; once
        # it sounds, 3 holds it, and 1~3 is one note under the slur.
        uc = _tied_unit((-1, (1, (1, 1)), 1, 1, 1), 3, (3, 4, 5),
                        (1, 3, 4, 5, 6, 7), (3, 4, 5))
        uc.make_sounding(1)
        assert [g for g in uc._rt.tie_groups if len(g) > 1] == [(1, 3)]
        assert _specs(uc) == {0: (1, 4, 5)}, _specs(uc)

    def test_a_first_note_tied_where_it_stands_takes_the_note_before_in(self):
        # Five beats, the last three slurred. Tying 3 to 2 makes 2~3 one note,
        # and the slur now begins on 2.
        uc = UC(tempus='5/4', prolatio=(1, 1, 1, 1, 1), beat='1/4', bpm=60)
        uc.apply_slur(node=[3, 4, 5])
        uc._rt.set_node_data(3, tied=True)
        assert [g for g in uc._rt.tie_groups if len(g) > 1] == [(2, 3)]
        assert _specs(uc) == {0: (2, 4, 5)}, _specs(uc)

    @pytest.mark.parametrize('slurred, left', [((3, 4, 5), {0: (4, 5)}), ((3, 4), {})])
    def test_a_tie_into_a_note_of_another_instrument_does_not_grow_the_slur(self, slurred, left):
        # No slur can be drawn across a change of instrument, so none grows
        # across one: 2~3 belongs to the first instrument's note, and what is
        # left of the slur stays if it is two notes.
        uc = UC(tempus='5/4', prolatio=(1, 1, 1, 1, 1), beat='1/4', bpm=60, inst='kl_tri')
        for leaf in (1, 2):
            uc.set_instrument(leaf, 'kl_saw')
        uc.apply_slur(node=list(slurred))
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            uc._rt.set_node_data(3, tied=True)
        assert _specs(uc) == left, _specs(uc)

    def test_a_tie_into_a_note_with_its_own_slur_leaves_it_under_that_one(self):
        # Slurs 1-2 and 3-4-5. Tying 3 to 2 makes 2~3 the end of the first
        # slur; 4 and 5 keep the second. No note is under two slurs.
        uc = UC(tempus='5/4', prolatio=(1, 1, 1, 1, 1), beat='1/4', bpm=60)
        uc.apply_slur(node=[1, 2])
        uc.apply_slur(node=[3, 4, 5])
        uc._rt.set_node_data(3, tied=True)
        assert _specs(uc) == {0: (1, 2), 1: (4, 5)}, _specs(uc)


# --------------------------------------------------------------------------
# Over- AND under-admission, over moves with ties and rests
# --------------------------------------------------------------------------

def _random_tree_recipe(rng):
    """A prolatio with rests, a set of tied leaves, and 1-2 slur selections."""
    def group(depth):
        if depth >= 2 or rng.random() < 0.5:
            return -1 if rng.random() < 0.12 else 1
        return (1, tuple(group(depth + 1) for _ in range(rng.randint(1, 3))))
    return tuple(group(0) for _ in range(rng.randint(3, 6)))


def _build(prolatio, tied, selections):
    uc = UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60)
    for leaf in tied:
        uc._rt.set_node_data(leaf, tied=True)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        for selection in selections:
            uc.apply_slur(node=list(selection))
    return uc


def _resegment(members, uc):
    """Runs ``apply_slur`` could author from ``members`` on the current tree.

    Written from the stated contract, not from the heal: a stored slur is
    consecutive in leaf order except for tie continuations of the member just
    before; anything else in between splits it; a run below two notes is not a
    slur.
    """
    order = list(uc._rt.leaf_nodes)
    index = {n: i for i, n in enumerate(order)}
    head_of = {c: g[0] for g in uc._rt.tie_groups for c in g[1:]}
    ordered = sorted((n for n in members if n in index), key=index.__getitem__)
    runs, run = [], []
    for n in ordered:
        if run and not all(head_of.get(order[i]) == run[-1]
                           for i in range(index[run[-1]] + 1, index[n])):
            runs.append(run)
            run = []
        run.append(n)
    if run:
        runs.append(run)
    return [tuple(r) for r in runs if len(r) >= 2]


def test_a_move_refuses_only_notes_the_composer_left_out():
    """Seeded property over trees with ties and rests, 1-2 slurs, one move.

    Over-admission (independent oracle): a note in an arc after the move must
    have been under an arc before -- a member, or a tie tail of one -- or have
    been carried by the move, or be new to the leaf surface.

    Under-admission (a relation, not a recorded value): the same move healed
    WITHOUT knowing what it placed is the behaviour every other verb still
    gets, and the behaviour before SLUR-A2. Knowing what the move placed may
    only take OUTSIDERS away from that answer. So the arcs must equal the
    placement-blind arcs with the outsiders removed and the runs re-cut by
    the contract's own contiguity rule (``_resegment``, written here).
    """
    rng = random.Random(20261204)
    over, under, cases, tied_cases = [], [], 0, 0
    for _ in range(900):
        prolatio = _random_tree_recipe(rng)
        probe = UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60)
        leaves = list(probe._rt.leaf_nodes)
        if len(leaves) < 3:
            continue
        tied = [n for n in leaves[1:] if rng.random() < 0.3]
        selections = []
        for _ in range(rng.randint(1, 2)):
            start = rng.randrange(0, len(leaves) - 1)
            stop = rng.randrange(start + 2, len(leaves) + 1)
            candidate = selections + [tuple(leaves[start:stop])]
            try:
                _build(prolatio, tied, candidate)
            except ValueError:
                continue
            selections = candidate
        if not selections:
            continue
        uc = _build(prolatio, tied, selections)
        blind = _build(prolatio, tied, selections)
        if not uc._slur_specs:
            continue

        root = uc._rt.root
        movable = [n for n in uc._rt.nodes if n != root]
        node = rng.choice(movable)
        targets = [p for p in uc._rt.nodes
                   if p != node and p not in uc._rt.descendants(node)
                   and p != uc._rt.parent(node)]
        if not targets:
            continue
        new_parent = rng.choice(targets)

        before_leaves = set(uc._rt.leaf_nodes)
        members = {n for spec in uc._slur_specs.values()
                   for n in spec['leaf_nodes']}
        under_an_arc = members | {c for g in uc._rt.tie_groups
                                  if g[0] in members for c in g[1:]}
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            uc._rt.move_subtree(node, new_parent)
            # the identical structural edit, announced with no placement
            super(CompositionalTree, blind._rt).move_subtree(node, new_parent)
            # ...and with no memory of the surface before it, which every edit
            # is otherwise compared with
            blind._surface_before = (set(), {})
            blind._rt._announce_leaf_surface_change()
        assert tuple(blind._rt.leaf_nodes) == tuple(uc._rt.leaf_nodes)
        carried = set(uc._rt.subtree_leaves(node))
        # NOT judged here, deliberately: a move can re-tie one of the arc's
        # own MEMBERS -- carry it next to a note, or take away the rest in
        # front of it, while it is flagged tied -- so that it becomes the tail
        # of a note the composer left out. The tie snap then takes that note
        # in whole (R15), music moved INTO a slurred note joining likewise
        # (Ryan, 2026-08-30). That path runs on the members themselves, before
        # any growth is considered, is unchanged by SLUR-A2, and is
        # the rule of the class above. A re-tied TAIL is judged: it was never
        # a member.
        leaves_now = set(uc._rt.leaf_nodes)
        members_now = set()
        for m in members:
            members_now.update([m] if m in leaves_now
                               else uc._rt.subtree_leaves(m))
        joined_by_tie = {g[0] for g in uc._rt.tie_groups
                         if members_now.intersection(g[1:])}
        outsiders = {n for n in uc._rt.leaf_nodes
                     if n in before_leaves and n not in under_an_arc
                     and n not in carried and n not in joined_by_tie}
        cases += 1
        tied_cases += any(len(g) > 1 for g in uc._rt.tie_groups)

        got = sorted(tuple(s['leaf_nodes']) for s in uc._slur_specs.values())
        admitted = sorted({n for run in got for n in run} & outsiders)
        if admitted:
            over.append((prolatio, tied, selections, node, new_parent,
                          admitted, got))
        expected = sorted(run for s in blind._slur_specs.values()
                          for run in _resegment(
                              set(s['leaf_nodes']) - outsiders, blind))
        if got != expected:
            under.append((prolatio, tied, selections, node, new_parent,
                          got, expected))
    assert cases >= 400 and tied_cases >= 200, (cases, tied_cases)
    assert (over, under) == ([], []), (
        f'OVER: {len(over)} of {cases} moves admitted a note the composer '
        f'left out; (prolatio, tied, selections, node, new_parent, '
        f'outsiders, arcs) first: {over[:2]} -- UNDER: {len(under)} of '
        f'{cases} moves refused more than the outsiders; (prolatio, tied, '
        f'selections, node, new_parent, got, expected) first: {under[:2]}')
