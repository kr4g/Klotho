"""``prune`` on a group puts its children where the group was.

Child order is ascending node id. Notes that grew after the bar was built have
the highest ids, so promoted beside the later beats they came out behind them:
split the second of four beats, dissolve the group, and its two halves played
last.
"""

import itertools

import pytest

from klotho.dynatos import Envelope
from klotho.thetos import CompositionalUnit as UC
from klotho.topos.graphs import Tree


def _named(uc, names):
    for n, name in zip(uc._rt.leaf_nodes, names):
        uc.set_mfields(n, name=name)
    return uc


def _names(uc):
    return ''.join(e.mfields['name'] for e in uc)


@pytest.mark.parametrize('prune', [lambda uc, n: uc.prune(n), lambda uc, n: uc._rt.prune(n)],
                         ids=['unit', 'tree'])
@pytest.mark.parametrize('beat', range(4))
def test_the_halves_of_a_beat_stay_where_the_beat_was(prune, beat):
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1))
    group = uc._rt.leaf_nodes[beat]
    uc.subdivide(group, (1, 2))
    _named(uc, 'abcde')
    prune(uc, group)
    assert _names(uc) == 'abcde'
    assert [uc._rt[n]['proportion'] for n in uc._rt.leaf_nodes] == [1] * (beat + 1) + [2] + [1] * (3 - beat)


def test_what_was_put_on_a_note_goes_with_it():
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), bpm=60)
    group = uc._rt.leaf_nodes[1]
    uc.subdivide(group, (1, (1, (1, 1))))
    a, b, c, d, e, f = uc._rt.leaf_nodes                 # b, (c d) under the group
    _named(uc, 'abcdef')
    uc.set_instrument(e, 'kl_saw')
    uc.apply_slur(node=[b, c, d])
    uc.set_pfields(f, amp=0.7)
    uc.apply_envelope(Envelope([0, 1]), 'pan', node=[a, b])
    uc.prune(group)
    assert _names(uc) == 'abcdef'
    on = {ev.mfields['name']: n for ev, n in zip(uc, uc._rt.leaf_nodes)}
    assert [k for k, n in on.items() if uc.get_instrument(n)] == ['e']
    assert [tuple(s['leaf_nodes']) for s in uc._slur_specs.values()] == [tuple(on[k] for k in 'bcd')]
    assert [k for k, n in on.items() if uc.get_pfield(n, 'amp')] == ['f']
    assert [k for k, n in on.items() if uc.get_pfield(n, 'pan') is not None] == ['a', 'b']


def test_every_node_of_a_grown_tree_can_be_dissolved_in_place():
    """Against a plain nested list, for every inner node of a tree grown out of order."""
    def grown():
        tree = Tree('r', ('a', 'b', 'c'))
        a, b, c = tree.successors(tree.root)
        for parent, names in ((b, 'xy'), (a, 'pq'), (c, 'z')):
            for name in names:
                tree.add_child(parent, label=name)
        x = tree.successors(b)[0]
        for name in 'uvw':
            tree.add_child(x, label=name)
        return tree

    def shape(tree, n):
        return (tree[n]['label'], [shape(tree, c) for c in tree.successors(n)])

    def dissolved(node, name):
        label, kids = node
        out = []
        for kid in kids:
            out += dissolved(kid, name)[1] if kid[0] == name else [dissolved(kid, name)]
        return (label, out)

    for name in 'abcx':
        tree = grown()
        want = dissolved(shape(tree, tree.root), name)
        tree.prune(next(n for n in tree.nodes if tree[n]['label'] == name))
        assert shape(tree, tree.root) == want
