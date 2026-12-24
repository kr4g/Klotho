"""Absorb at the arc's EDGES, and the net that has to land before widening it.

SLUR-1 made ABSORB the single overlay policy: a member that grows children
hands its place to the leaves it grew. The rule it shipped tests provenance
-- every other sounding leaf under the newcomer's parent must already belong
to this overlay -- but it looked for candidates GEOMETRICALLY, inside
``low < i < high`` over the arc's own member positions.

Growth at the FIRST member arrives before ``low`` and growth at the LAST
member arrives after ``high``, so neither could ever be seen. Measured on a
two-note slur whose last member grows three children::

    uc.subdivide(member, (1, 1, 1))    -> (2, 5, 6, 7)     the whole growth
    three add_child(member)            -> (2, 5)           two leaves lost

and the same at the head, where three prepends left ``(7, 3)`` where the
one-shot form gives ``(5, 6, 7, 3)``. At the lowering surface the arc's
``_slur_end`` moved from t=2.667 to t=2.0: the legato releases two thirds of
a beat early and two sounding leaves sit outside the arc entirely.

The window also contradicts a principle this repo already shipped a test for
-- ``test_raw_subdivide_at_the_slur_edge_extends_the_arc_onto_the_new_leaves``
says in its own name that the tail EXTENDS rather than retreats -- so the
geometry was never the rule. Provenance was. The fix drops the positional
window and derives candidates structurally instead: only leaves sharing a
parent with a leaf the overlay already covers can pass the provenance test at
all, so that is the set worth scanning.

**Widening an admission window trades a refusal defect for an admission
defect, and admission is the worse one**: an over-admitting rule silently
draws a slur over notes the composer never selected, and no suite count can
see it. So the authorability oracle below lands first and runs over every
door, in both this module and as a net for the next person to touch this.
"""

import copy
import warnings
from fractions import Fraction

import pytest

from klotho.chronos.temporal_units.algorithms import modulate_tempo
from klotho.dynatos.envelopes import Envelope
from klotho.thetos import CompositionalUnit as UC


# --------------------------------------------------------------------------
# The oracle
# --------------------------------------------------------------------------

def slur_contract_violations(uc):
    """Every way a stored slur spec can be one ``apply_slur`` would refuse.

    Independent of the heal: it reads only the tree and the stored specs, and
    restates the public constructor's own preconditions. Returns a list of
    strings, empty when every spec is authorable.
    """
    problems = []
    order = list(uc._rt.leaf_nodes)
    index = {leaf: i for i, leaf in enumerate(order)}
    head_of = {}
    for group in uc._rt.tie_groups:
        for continuation in group[1:]:
            head_of[continuation] = group[0]

    seen_leaves = {}
    for slur_id, spec in uc._slur_specs.items():
        members = list(spec['leaf_nodes'])

        if len(members) < 2:
            problems.append(f'slur {slur_id}: {len(members)} members, '
                            f'apply_slur requires at least two')
            continue
        if len(set(members)) != len(members):
            problems.append(f'slur {slur_id}: duplicate members {members}')
        for leaf in members:
            if leaf not in index:
                problems.append(f'slur {slur_id}: member {leaf} is not a leaf')
                continue
            if uc._rt[leaf].get('proportion', 1) < 0:
                problems.append(f'slur {slur_id}: member {leaf} is a rest')
            if leaf in head_of:
                problems.append(f'slur {slur_id}: member {leaf} is a tie '
                                f'continuation, not a note (charter sect 8)')
            if leaf in seen_leaves:
                problems.append(f'slur {slur_id}: leaf {leaf} is already in '
                                f'slur {seen_leaves[leaf]}')
            seen_leaves[leaf] = slur_id

        placed = [m for m in members if m in index]
        if placed != sorted(placed, key=index.__getitem__):
            problems.append(f'slur {slur_id}: members out of time order '
                            f'{members}')

        for previous, following in zip(placed, placed[1:]):
            for i in range(index[previous] + 1, index[following]):
                between = order[i]
                if head_of.get(between) != previous:
                    problems.append(
                        f'slur {slur_id}: leaf {between} sits inside the span '
                        f'unslurred, so apply_slur could not author this')
    return problems


def envelope_contract_violations(uc):
    """The same, for control envelopes: a stored subset must resolve to
    leaves, with no rest and no duplicate."""
    problems = []
    leaves = set(uc._rt.leaf_nodes)
    for env_id, desc in uc._control_envelopes.items():
        subset = desc.get('leaf_subset')
        if subset is None:
            continue
        if len(set(subset)) != len(subset):
            problems.append(f'envelope {env_id}: duplicate targets {subset}')
        for leaf in subset:
            if leaf not in leaves:
                problems.append(f'envelope {env_id}: target {leaf} is not a leaf')
    return problems


# --------------------------------------------------------------------------
# Fixtures and doors
# --------------------------------------------------------------------------

def _two_note_slur():
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60,
            pfields={'freq': 440})
    leaves = list(uc._rt.leaf_nodes)
    slur_id = uc.apply_slur([leaves[1], leaves[2]])
    return uc, leaves, slur_id


def _members(uc):
    return {k: tuple(v['leaf_nodes']) for k, v in uc._slur_specs.items()}


#: (name, callable) -- each grows *target* by three leaves, one way or another.
GROWTH_DOORS = [
    ('subdivide',
     lambda uc, target: uc.subdivide(target, (1, 1, 1))),
    ('raw_subdivide',
     lambda uc, target: uc._rt.subdivide(target, (1, 1, 1))),
    ('add_child_x3',
     lambda uc, target: [uc._rt.add_child(target, proportion=1)
                         for _ in range(3)]),
    ('insert_child_prepend_x3',
     lambda uc, target: [uc._rt.insert_child(target, 0, proportion=1)
                         for _ in range(3)]),
]


class TestGrowthAtTheArcEdgesJoinsTheArc:
    """The defect itself. A player reading the passage sees the arc's last
    note divided into three; the arc covers all three and ends where it
    always ended. It does not retreat onto the first of them.

    Expected failures until 2026-12-24 (ABSORB-1): the seam could not tell a
    note that grew from one the composer had left out. It can now, and it
    remembers which groups were one member of the overlay before they grew.
    """

    @pytest.mark.parametrize('door,grow', GROWTH_DOORS, ids=[d[0] for d in GROWTH_DOORS])
    @pytest.mark.parametrize('edge', ['first', 'last'])
    def test_the_whole_growth_joins_whichever_edge_grew(self, door, grow, edge):
        uc, leaves, slur_id = _two_note_slur()
        target = leaves[1] if edge == 'first' else leaves[2]

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            grow(uc, target)

        grown = tuple(uc._rt.subtree_leaves(target))
        assert len(grown) == 3, 'fixture did not grow three leaves'
        members = set(uc._slur_specs[slur_id]['leaf_nodes'])
        assert set(grown) <= members, (
            f'{door}/{edge}: only {sorted(set(grown) & members)} of the three '
            f'grown leaves {sorted(grown)} joined the arc'
        )

    @pytest.mark.parametrize('edge', ['first', 'last'])
    def test_the_arc_spans_the_same_music_however_the_growth_arrived(self, edge):
        """One-shot and stepwise must agree here. SLUR-A5's ruled divergence
        is about growth CONTAINING A REST -- by the time the third child
        arrives, the rest has already split the arc. No rest is involved
        below, so the two forms are describing the same music and must say
        the same thing."""
        one_shot, leaves, slur_id = _two_note_slur()
        stepwise, other_leaves, other_id = _two_note_slur()
        index = 1 if edge == 'first' else 2

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            one_shot.subdivide(leaves[index], (1, 1, 1))
            target = other_leaves[index]
            for _ in range(3):
                if edge == 'first':
                    stepwise._rt.insert_child(target, 0, proportion=1)
                else:
                    stepwise._rt.add_child(target, proportion=1)

        def span(uc, sid):
            events = uc.events
            starts = [r['start'] for _, r in events.iterrows()
                      if r.get('_slur_start') == 1.0]
            ends = [r['start'] + r['dur'] for _, r in events.iterrows()
                    if r.get('_slur_end') == 1.0]
            return starts, ends

        assert span(one_shot, slur_id) == span(stepwise, other_id), (
            f'{edge}: the arc sounds over a different stretch of time '
            f'depending on how the growth arrived'
        )

    def test_the_envelope_half_extends_too(self):
        """The two overlays share the helper, so they share the defect. An
        envelope whose last target grows must keep ramping over the new
        leaves rather than stopping short of its own endpoint."""
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60,
                pfields={'amp': 0.1})
        leaves = list(uc._rt.leaf_nodes)
        uc.apply_envelope(Envelope([0., 1.], times=[2.]), 'amp',
                          node=[leaves[1], leaves[2]], control=True)

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            for _ in range(3):
                uc._rt.add_child(leaves[2], proportion=1)

        (desc,) = uc._control_envelopes.values()
        grown = set(uc._rt.subtree_leaves(leaves[2]))
        assert grown <= set(desc['leaf_subset']), (
            f'the envelope covers {desc["leaf_subset"]} and the growth was '
            f'{sorted(grown)} -- the ramp stops short of its own endpoint'
        )


class TestNothingIsAdmittedThatWasNotSelected:
    """The net that had to land before the window was widened.

    Every case here already passed before the fix. That is the point: they
    are not evidence the fix works, they are evidence it did not buy its
    result by admitting music the composer never chose.
    """

    #: ``(root index to insert at, does the arc survive)``. Position 1 lands
    #: BETWEEN the two slurred beats and breaks their adjacency, so the arc
    #: cannot survive; position 2 lands just after the arc's tail, so it
    #: survives and the newcomer is the intruder this class is named for.
    INSERTION_SITES = [(1, False), (2, True)]

    @pytest.mark.parametrize('at,survives', INSERTION_SITES,
                             ids=['between', 'after'])
    def test_an_insertion_beside_uncovered_music_is_still_an_intruder(
            self, at, survives):
        """AF-3.5: this only ever ran at ``at=1``, where the insert breaks the
        arc's adjacency and the slur dies outright. ``_members(uc)`` came back
        ``{}``, the loop ran zero times, and "no arc grew" was true because no
        arc remained. The ``after`` case keeps an arc alive so the size check
        is actually made, and each case now states which outcome it expects.
        """
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60,
                pfields={'freq': 440})
        leaves = list(uc._rt.leaf_nodes)
        uc.apply_slur([leaves[0], leaves[1]])

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            uc._rt.insert_child(uc._rt.root, at, proportion=1)

        assert slur_contract_violations(uc) == []
        members = _members(uc)
        assert bool(members) is survives, (
            f'insert at {at}: expected the arc to '
            f'{"survive" if survives else "dissolve"}, got {members}')
        for spec in members.values():
            assert len(spec) == 2, (
                f'insert at {at} grew the arc from 2 members to {len(spec)}: '
                f'{spec} -- the newcomer was never selected by the composer')


    #: ``(door, index or None, does the arc survive)``. The newcomer lands
    #: BETWEEN the two arc members for ``add_child`` and index 2, so their
    #: adjacency breaks and the arc dies; at index 0 or 1 it lands before
    #: them and the arc lives on with exactly the notes it started with.
    SIBLING_DOORS = [('add_child', None, False), ('insert_at_0', 0, True),
                     ('insert_at_1', 1, True), ('insert_at_2', 2, False)]

    @pytest.mark.parametrize('door,at,survives', SIBLING_DOORS,
                             ids=[d[0] for d in SIBLING_DOORS])
    def test_a_sibling_the_overlay_does_not_cover_refuses_the_newcomer(
            self, door, at, survives):
        """Provenance, stated as its own test. Parent holds a sounding leaf
        outside the arc, so nothing under it may join.

        **AF-3.5 -- this had two faults that hid each other.**

        1. Its only door was ``add_child``, which drops the newcomer BETWEEN
           the two arc members and so dissolves the arc. ``after`` came back
           ``None``, the whole ``if`` body was skipped and the provenance
           loop ran zero times: nothing was ever checked.
        2. Membership was compared as ``set(after['leaf_nodes']) - before``,
           a set difference over RAW NODE IDS taken across an edit that
           renumbers them. Measured on the ``insert_at_0`` door: ids go
           ``{3, 4}`` -> ``{4, 6}``, which reads as "leaf 6 joined and leaf 3
           left" when, tracked by a marker pfield, the members are the very
           same two notes. Had the loop ever run it would have reported a
           newcomer that does not exist.

        Both are fixed here: every door is exercised with the outcome it
        must produce, and membership is compared by a per-leaf MARKER rather
        than by an id that the tree is free to reassign.
        """
        uc = UC(tempus='4/4', prolatio=((2, (1, 1)), 1, 1), beat='1/4',
                bpm=60, pfields={'freq': 440})
        leaves = list(uc._rt.leaf_nodes)
        for i, leaf in enumerate(leaves):
            uc.set_pfields(leaf, freq=100 + i)
        mark = lambda n: uc._rt[n].get('freq')

        slur_id = uc.apply_slur([leaves[1], leaves[2]])
        before = {mark(n) for n in uc._slur_specs[slur_id]['leaf_nodes']}
        group = uc._rt.parent(leaves[1])
        assert mark(leaves[0]) not in before and (
            uc._rt.parent(leaves[0]) is group), (
            'fixture: the group must hold a sounding leaf the arc misses')

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            if at is None:
                uc._rt.add_child(group, proportion=1)
            else:
                uc._rt.insert_child(group, at, proportion=1)

        after = uc._slur_specs.get(slur_id)
        assert (after is not None) is survives, (
            f'{door}: expected the arc to '
            f'{"survive" if survives else "dissolve"}, got {after}')
        if after is None:
            return

        now = {mark(n) for n in after['leaf_nodes']}
        # The newcomer carries no marker, so it is detectable by identity
        # rather than by an id the edit may have reassigned.
        assert now == before, (
            f'{door}: the arc\'s membership changed from {sorted(before)} to '
            f'{sorted(now, key=lambda v: (v is None, v))} -- the inserted '
            f'note (marker None) was never selected by the composer, and no '
            f'selected note may be dropped either')

    @pytest.mark.parametrize('door,grow', GROWTH_DOORS, ids=[d[0] for d in GROWTH_DOORS])
    def test_two_slurs_never_come_to_share_a_leaf(self, door, grow):
        """The ``mine()`` guard, whose only failure mode is silent. SLUR-1
        recorded the foreign-slur case as unreachable armour; measured, an
        absorb CAN admit a foreign slur's member and only that filter strips
        it. So it is load-bearing, and this is the net that says so if anyone
        simplifies it away."""
        uc = UC(tempus='8/4', prolatio=(1,) * 8, beat='1/4', bpm=60,
                pfields={'freq': 440})
        leaves = list(uc._rt.leaf_nodes)
        uc.apply_slur([leaves[1], leaves[2]])
        uc.apply_slur([leaves[4], leaves[5]])

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            grow(uc, leaves[2])

        assert slur_contract_violations(uc) == []

    @pytest.mark.parametrize('door,grow', GROWTH_DOORS, ids=[d[0] for d in GROWTH_DOORS])
    @pytest.mark.parametrize('shape', ['flat', 'wrapped'])
    def test_every_stored_spec_stays_authorable(self, door, grow, shape):
        """The oracle over the matrix, on both a flat tree and a wrapped one.

        The wrapped shape is not decoration: SLUR-1's own root-exemption
        defect made ``(1,1,1,1)`` and ``((4,(1,1,1,1)),)`` -- identical music
        -- answer differently, so a rule claimed to be structure-insensitive
        is a claim to verify.
        """
        prolatio = (1, 1, 1, 1) if shape == 'flat' else ((4, (1, 1, 1, 1)),)
        uc = UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60,
                pfields={'freq': 440})
        leaves = list(uc._rt.leaf_nodes)
        uc.apply_slur([leaves[1], leaves[2]])

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            grow(uc, leaves[2])

        assert slur_contract_violations(uc) == []
        assert envelope_contract_violations(uc) == []

    @pytest.mark.parametrize('door,grow', GROWTH_DOORS, ids=[d[0] for d in GROWTH_DOORS])
    def test_a_rest_among_the_growth_still_splits_the_arc(self, door, grow):
        """Absorption must not swallow a rest. Whatever survives is still
        authorable, and no member is a rest."""
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60,
                pfields={'freq': 440})
        leaves = list(uc._rt.leaf_nodes)
        uc.apply_slur([leaves[1], leaves[2]])

        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            grow(uc, leaves[2])
            grown = list(uc._rt.subtree_leaves(leaves[2]))
            uc.make_rest(grown[1])

        assert slur_contract_violations(uc) == []


class TestTheFlatAndWrappedTreesAgree:
    """Same music, same answer, whatever the brackets. The rule SLUR-1
    established when it removed the root exemption, extended to the edges."""

    @pytest.mark.parametrize('edge', ['first', 'last'])
    def test_edge_growth_answers_the_same_under_a_wrapper(self, edge):
        def build(prolatio):
            uc = UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60,
                    pfields={'freq': 440})
            leaves = list(uc._rt.leaf_nodes)
            uc.apply_slur([leaves[1], leaves[2]])
            target = leaves[1] if edge == 'first' else leaves[2]
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')
                for _ in range(3):
                    if edge == 'first':
                        uc._rt.insert_child(target, 0, proportion=1)
                    else:
                        uc._rt.add_child(target, proportion=1)
            return uc, target

        flat, flat_target = build((1, 1, 1, 1))
        wrapped, wrapped_target = build(((4, (1, 1, 1, 1)),))

        def joined(uc, target):
            grown = set(uc._rt.subtree_leaves(target))
            members = {n for s in uc._slur_specs.values()
                       for n in s['leaf_nodes']}
            return len(grown & members), len(grown)

        assert joined(flat, flat_target) == joined(wrapped, wrapped_target)


class TestWhatOpensTheEdges:
    """Only a group that was one member of the overlay before it grew."""

    @staticmethod
    def _bar(prolatio=(1, 1, 1, 1)):
        return UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60)

    @staticmethod
    def _arcs(uc):
        return [tuple(s['leaf_nodes']) for s in uc._slur_specs.values()]

    def test_a_note_added_beside_a_whole_slurred_group_stays_out(self):
        uc = self._bar(((1, (1, 1)), 1, 1))
        a, b, c, d = uc._rt.leaf_nodes
        uc.apply_slur([a, b])
        uc._rt.add_child(uc._rt.parent(a), proportion=1)
        assert self._arcs(uc) == [(a, b)]

    def test_drawn_after_the_growth_it_covers_what_was_selected(self):
        uc = self._bar()
        a, b, c, d = uc._rt.leaf_nodes
        for _ in range(2):
            uc._rt.add_child(b, proportion=1)
        x, y = uc._rt.successors(b)
        uc.apply_slur([x, y])
        uc._rt.add_child(b, proportion=1)
        assert self._arcs(uc) == [(x, y)]

    def test_a_group_inside_the_growth_grows_with_it(self):
        uc = self._bar()
        a, b, c, d = uc._rt.leaf_nodes
        uc.apply_slur([b, c])
        for _ in range(2):
            uc._rt.add_child(c, proportion=1)
        last = uc._rt.leaf_nodes[-2]
        for _ in range(2):
            uc._rt.add_child(last, proportion=1)
        assert self._arcs(uc) == [(b, *uc._rt.subtree_leaves(c))]

    def test_two_orders_of_adding_give_one_slur(self):
        """SLUR-A6: the same final rhythm, the same arc."""
        def built(order):
            uc = self._bar((1, 1))
            uc.apply_slur(node=uc._rt.root)
            first = uc._rt.leaf_nodes[0]
            for at in order:
                uc._rt.insert_child(first, at, proportion=1)
            leaves = uc._rt.leaf_nodes
            return [tuple(leaves.index(n) for n in arc) for arc in self._arcs(uc)]

        assert {str(built(o)) for o in ((0, 0, 0), (0, 1, 2), (0, 1, 0), (0, 0, 1), (0, 1, 1))} == {'[(0, 1, 2, 3)]'}

    @pytest.mark.parametrize('dup', [lambda uc: uc.copy(), copy.deepcopy])
    def test_a_copy_remembers(self, dup):
        uc = self._bar()
        a, b, c, d = uc._rt.leaf_nodes
        uc.apply_slur([b, c])
        uc._rt.add_child(c, proportion=1)
        twin = dup(uc)
        twin._rt.add_child(c, proportion=1)
        assert self._arcs(twin) == [(b, *twin._rt.subtree_leaves(c))]
        assert self._arcs(uc) == [(b, *uc._rt.subtree_leaves(c))]


@pytest.mark.parametrize('door', [lambda uc: uc, lambda uc: uc._rt], ids=['unit', 'tree'])
def test_a_note_silenced_and_brought_back_is_under_its_envelope_again(door):
    uc = UC(tempus='4/4', prolatio=((1, (1, 1, 1)), 1, 1), beat='1/4', bpm=60)
    a, b, c, d, e = uc._rt.leaf_nodes
    uc.apply_envelope(Envelope([0., 1.]), 'amp', node=[a, b, c, d], control=True)
    door(uc).make_rest(b)
    assert uc.resolved_control_envelopes()[0]['target_nodes'] == [a, c, d]
    door(uc).make_sounding(b)
    assert uc.resolved_control_envelopes()[0]['target_nodes'] == [a, b, c, d]


def test_a_rest_put_between_a_slurred_note_and_its_tie_keeps_the_rest_of_it_slurred():
    """The first note is gone, so node ids shift under the edit: the tail must
    still be known as the slurred note's own."""
    def slurred(drop_first):
        uc = UC(tempus='6/4', prolatio=(1, 1, 1.0, 1, 1), beat='1/4', bpm=60)
        x, b, tail, c, d = uc._rt.leaf_nodes
        if drop_first:
            uc.remove_subtree(x)
        uc.apply_slur(uc._rt.leaf_nodes[-4:])
        at = list(uc._rt.leaf_nodes).index(b) + 1
        uc._rt.insert_child(uc._rt.root, at, proportion=-1)
        order = uc._rt.leaf_nodes
        return [tuple(len(order) - order.index(n) for n in s['leaf_nodes'])
                for s in uc._slur_specs.values()]

    assert slurred(True) == slurred(False) == [(3, 2, 1)]


def test_a_rest_before_a_note_left_out_does_not_bring_it_in():
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60, pfields={'amp': 0.1})
    a, b, c, z = uc._rt.leaf_nodes
    uc.apply_envelope(Envelope([0., 1.]), 'amp', node=[a, b, c], control=True)
    new = uc._rt.insert_child(uc._rt.root, 1, proportion=1)
    uc.set_mfields(new, name='left out')
    uc._rt.remove_subtree(uc._rt.leaf_nodes[-1])
    uc._rt.insert_child(uc._rt.root, 1, proportion=-1)
    (amp,) = [e.pfields['amp'] for e in uc if e.mfields.get('name') == 'left out']
    assert amp == 0.1


def test_a_slurred_note_split_and_emptied_again_is_still_slurred():
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
    a, b, c, d = uc._rt.leaf_nodes
    uc.apply_slur([b, c, d])
    uc._rt.remove_subtree(uc._rt.add_child(d, proportion=1))
    assert _members(uc) == {0: (b, c, d)}


class TestANoteLeftOutInsideAGroupThatGrew:
    """The nearest note that grew decides what a new one belongs to."""

    @staticmethod
    def _uc():
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60, pfields={'amp': 0.5})
        a, b, c, d = uc._rt.leaf_nodes
        return uc, a, b, c

    def test_a_slur(self):
        uc, a, b, c = self._uc()
        uc.apply_slur([a, b])
        uc.subdivide(b, (1, 1, 1))
        x, w, y = uc._rt.successors(b)
        uc.make_rest(y)
        uc.make_sounding(y)
        uc.apply_slur([y, c])
        y1 = uc._rt.add_child(y, proportion=1)
        assert _members(uc) == {0: (a, x, w), 1: (y1, c)}
        assert slur_contract_violations(uc) == []

    def test_an_envelope(self):
        uc, a, b, c = self._uc()
        uc.apply_envelope(Envelope([0., 1.]), 'amp', node=[a, b], control=True)
        uc.subdivide(b, (1, 1))
        x, y = uc._rt.successors(b)
        uc.set_instrument(y, 'kl_saw')                       # cuts it: y has its own piece
        (piece,) = [i for i, d in uc._control_envelopes.items() if d['leaf_subset'] == (y,)]
        uc.remove_envelope(piece)
        uc.set_pfields(y, amp=0.05)
        y1 = uc._rt.add_child(y, proportion=1)
        assert uc.get_pfield(y1, 'amp') == 0.05


class TestTwoEnvelopesNeverHoldOneNote:
    """``apply_envelope`` refuses to draw it, so no edit may bring it about."""

    @staticmethod
    def _held_twice(uc):
        got = [n for e in uc.resolved_control_envelopes() for n in e['target_nodes']]
        return sorted({n for n in got if got.count(n) > 1})

    def _two(self, prolatio, first, second):
        uc = UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60)
        n = uc._rt.leaf_nodes
        uc.apply_envelope(Envelope([0., 1.]), 'amp', node=[n[i] for i in first], control=True)
        uc.apply_envelope(Envelope([.2, .3]), 'amp', node=[n[i] for i in second], control=True)
        return uc, n

    def test_a_rest_between_a_note_and_its_tie(self):
        uc, (a, b, tail, d) = self._two((1, 1, 1.0, 1), (0, 1), (2, 3))
        uc._rt.insert_child(uc._rt.root, 2, proportion=-1)
        assert self._held_twice(uc) == []
        assert [e.pfields.get('amp') for e in uc][3] == 0.2

    @pytest.mark.parametrize('door', [lambda uc: uc, lambda uc: uc._rt], ids=['unit', 'tree'])
    @pytest.mark.parametrize('prolatio', [(1, 1, 1, 1), ((2, (1, 1)), 1, 1)], ids=['notes', 'a group'])
    def test_a_silent_note_belongs_to_the_one_drawn_last(self, door, prolatio):
        uc = UC(tempus='4/4', prolatio=prolatio, beat='1/4', bpm=60)
        a, b, c, d = uc._rt.leaf_nodes
        uc.apply_envelope(Envelope([0., 1.]), 'amp', node=[a, b], control=True)
        door(uc).make_rest(b)
        uc.apply_envelope(Envelope([.8, .9]), 'amp', node=[b, c], control=True)
        door(uc).make_sounding(b)
        uc.subdivide(a, (1, 1))
        assert self._held_twice(uc) == []
        assert uc.get_pfield(b, 'amp') == 0.8

    def test_a_note_moved_into_a_group_another_one_was_drawn_on(self):
        uc = UC(tempus='4/4', prolatio=((2, (1, 1)), 1, 1), beat='1/4', bpm=60)
        a, b, c, d = uc._rt.leaf_nodes
        group = uc._rt.parent(a)
        uc.apply_envelope(Envelope([0., 1.]), 'amp', node=group, control=True)
        uc.apply_envelope(Envelope([.2, .3]), 'amp', node=[c, d], control=True)
        uc._rt.move_subtree(c, group)
        assert self._held_twice(uc) == []
        assert uc.get_pfield(c, 'amp') <= 0.3

    def test_a_note_moved_into_a_group_another_one_grew(self):
        uc, (a, b, c, d) = self._two((1, 1, 1, 1), (0, 1), (2, 3))
        uc._rt.add_child(b, proportion=1)
        uc._rt.move_subtree(c, b)
        assert self._held_twice(uc) == []


class TestTheRecordGoesWithTheOverlay:

    def test_to_the_piece_a_rest_cuts_off(self):
        """One child under d, a rest before c, then a second child; or the rest first."""
        arcs = []
        for rest_at in (0, 1):
            uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
            uc.apply_slur(node=uc._rt.root)
            for step in range(3):
                last = list(uc._rt.successors(uc._rt.root))[-1]
                if step == rest_at:
                    uc._rt.insert_child(uc._rt.root, 2, proportion=-1)
                else:
                    uc._rt.add_child(last, proportion=1)
            order = uc._rt.leaf_nodes
            arcs.append(sorted(tuple(order.index(n) for n in m) for m in _members(uc).values()))
        assert arcs == [[(0, 1), (3, 4, 5)]] * 2

    def test_to_the_piece_another_voice_cuts_off(self):
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
        a, b, c, d = uc._rt.leaf_nodes
        uc.apply_envelope(Envelope([0., 1.]), 'amp', node=[a, b, c], control=True)
        uc._rt.add_child(c, proportion=1)
        uc._rt.set_instrument(c, 'kl_saw')
        new = uc._rt.add_child(c, proportion=1)
        assert uc.get_pfield(new, 'amp') == pytest.approx(5 / 6)

    def test_two_notes_added_in_one_edit(self):
        from klotho.chronos import RhythmTree
        for more in ((), (3,)):
            uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
            n = uc._rt.leaf_nodes
            uc.apply_slur([n[1], n[2], *(n[i] for i in more)])
            uc._rt.add_child(n[2], proportion=1)
            uc._rt.add_subtree(n[2], RhythmTree(subdivisions=(1, 1)))
            assert _members(uc) == {0: (n[1], *uc._rt.subtree_leaves(n[2]), *(n[i] for i in more))}

    @pytest.mark.parametrize('dup', [lambda uc: uc * Fraction(1, 1), lambda uc: uc._copy_rebuild(),
                                     lambda uc: modulate_tempo(uc, '1/4', 90)], ids=['scaled', 'rebuilt', 'tempo'])
    def test_to_a_rebuilt_copy(self, dup):
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=60)
        n = uc._rt.leaf_nodes
        uc.apply_slur([n[1], n[2]])
        uc._rt.add_child(n[2], proportion=1)
        twin = dup(uc)
        group = twin._rt.successors(twin._rt.root)[2]
        twin._rt.add_child(group, proportion=1)
        assert len(_members(twin)[0]) == 3
