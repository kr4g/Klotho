"""Every verb of a unit that takes a node takes it by id, by handle, or as the
numpy integer a ``node_id`` column holds; the verbs that can act on several
notes take several.

Docket: OPS-20, CAND-177, LAYER-26, RETRO-23.
"""

import numpy as np
import pytest

from klotho.chronos import RhythmTree, TemporalUnit as UT
from klotho.thetos import CompositionalUnit as UC


def _uc():
    uc = UC(tempus='4/4', prolatio=(1, (2, (1, 1)), 1), pfields={'amp': 0.1})
    uc.set_pfields(uc._rt.leaf_nodes[0], amp=0.9)
    uc.set_instrument(uc._rt.leaf_nodes[0], 'kl_saw')
    return uc


def _first(uc):
    return uc._rt.leaf_nodes[0]


SPELLINGS = {
    'id': lambda uc, n: n,
    'handle': lambda uc, n: next(h for h in uc.leaves if h.id == n),
    'selector of one': lambda uc, n: uc.leaves[list(uc._rt.leaf_nodes).index(n):][:1],
    'numpy': lambda uc, n: np.int64(n),
    'list of one': lambda uc, n: [n],
}

VERBS = {
    'get_pfield': lambda uc, n: uc.get_pfield(n, 'amp'),
    'get_mfield': lambda uc, n: uc.get_mfield(n, 'group'),
    'get_instrument': lambda uc, n: uc.get_instrument(n),
    'set_pfields': lambda uc, n: uc.set_pfields(n, amp=0.5),
    'set_instrument': lambda uc, n: uc.set_instrument(n, 'kl_sine'),
    'make_rest': lambda uc, n: uc.make_rest(n),
    'clear_parameters': lambda uc, n: uc.clear_parameters(n),
    'subdivide': lambda uc, n: uc.subdivide(n, (1, 1)),
    'graft_subtree': lambda uc, n: uc.graft_subtree(n, RhythmTree(meas='1/4', subdivisions=(1, 2))) and None,
    'add_child': lambda uc, n: uc.add_child(n, proportion=1) and None,
    'prune': lambda uc, n: uc.prune(n),
    'remove_subtree': lambda uc, n: uc.remove_subtree(n),
    'from_subtree': lambda uc, n: _state(uc.from_subtree(n)),
}


def _state(uc):
    return [(round(e.start, 9), round(e.duration, 9), e.pfields.get('amp'), str(uc.get_instrument(e.node_id)))
            for e in uc]


@pytest.mark.parametrize('spelling', [s for s in SPELLINGS if s != 'id'])
@pytest.mark.parametrize('verb', VERBS)
def test_a_verb_does_the_same_however_the_node_is_named(verb, spelling):
    plain, other = _uc(), _uc()
    expected = VERBS[verb](plain, _first(plain))
    got = VERBS[verb](other, SPELLINGS[spelling](other, _first(other)))
    assert got == expected
    assert _state(other) == _state(plain)


@pytest.mark.parametrize('cls', [UT, UC])
def test_several_notes_are_subdivided_at_once(cls):
    unit = cls(tempus='4/4', prolatio=(1, 1, 1, 1), bpm=60)
    a, b, c, d = unit._rt.leaf_nodes
    unit.subdivide([a, c], (1, 1))
    assert [round(x, 9) for x in unit.durations] == [0.5, 0.5, 1, 0.5, 0.5, 1]
    unit.subdivide(unit.leaves, (1, 1))
    assert len(unit) == 12


def test_each_subdivided_note_hands_on_its_own_values():
    uc = UC(tempus='4/4', prolatio=(1, 1), pfields={'amp': lambda c: c.index + 1})
    uc.subdivide(uc._rt.leaf_nodes, (1, 1))
    assert [e.pfields['amp'] for e in uc] == [1, 1, 2, 2]


def test_a_refused_subdivision_changes_nothing():
    uc = _uc()
    before = _state(uc)
    with pytest.raises(ValueError):
        uc.subdivide([_first(uc), uc._rt.root], (1, 1))
    assert _state(uc) == before


def test_a_verb_for_one_node_refuses_several_by_name():
    uc = _uc()
    with pytest.raises(ValueError, match='prune requires a single-node selector; got 4'):
        uc.prune(uc.leaves)


@pytest.mark.parametrize('nonsense', [1.5, None, True, 'x', [1, 'x']])
def test_something_that_is_no_node_is_named_in_the_refusal(nonsense):
    with pytest.raises(TypeError, match='node must be a node id'):
        _uc().get_pfield(nonsense, 'amp')


def test_a_handle_of_another_unit_is_refused():
    with pytest.raises(ValueError, match='different owner'):
        _uc().prune(_uc().leaves[0])
