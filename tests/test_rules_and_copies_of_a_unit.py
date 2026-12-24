"""A rule on a passage, a value on one note of it, and copies of the unit.

Docket: CAND-164 (a note's own value lost to a rule above it), RETRO-17
(open: scaling before the first read), LAYER-23 (a deep copy served the source's
event table), RETRO-9 (``uc.pt.group`` out of date).
"""

import copy
import random
from fractions import Fraction as F

import pytest

from klotho.chronos import TemporalUnit as UT
from klotho.chronos.temporal_units.algorithms import modulate_tempo, modulate_tempus
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.parameters.bind import Bind


def _amps(uc):
    return [e.pfields.get('amp') for e in uc]


def test_a_note_keeps_its_own_value_under_a_rule():
    uc = UC(prolatio=(1, (1, (1, 1)), 1))
    uc.set_pfields(uc._rt.root, amp=Bind(lambda: 0.2))
    a, b, c, d = uc._rt.leaf_nodes
    uc.set_pfields(b, amp=0.9)
    assert _amps(uc) == [0.2, 0.9, 0.2, 0.2] == list(uc.events['amp'])
    assert [uc.pt.get_pfield(n, 'amp') for n in (a, b, c, d)] == _amps(uc)
    group = uc._rt.parent(b)
    uc.set_pfields(group, amp=0.5)                       # a later write above two of them
    assert _amps(uc) == [0.2, 0.5, 0.5, 0.2]


def test_a_note_keeps_its_own_track_under_a_rule_for_tracks():
    uc = UC(prolatio=(1, 1), mfields={'group': Bind(lambda: 'rule')})
    uc.set_mfields(uc._rt.leaf_nodes[1], group='own')
    assert [e.mfields['group'] for e in uc] == ['rule', 'own'] == list(uc.events['group'])


def test_a_rule_below_a_rule_wins_for_its_notes():
    uc = UC(prolatio=((1, (1, 1)), 1), pfields={'amp': Bind(lambda: 1)})
    uc.set_pfields(uc._rt.parent(uc._rt.leaf_nodes[0]), amp=Bind(lambda: 2))
    assert _amps(uc) == [2, 2, 1]


SCALES = pytest.mark.parametrize('scale', [
    lambda uc: uc * F(2), lambda uc: uc / F(2),
    lambda uc: modulate_tempo(uc, '1/4', 120), lambda uc: modulate_tempus(uc, 1, '3/4'),
], ids=['times', 'divided', 'tempo', 'tempus'])


@SCALES
def test_scaling_keeps_the_draws_that_were_heard(scale):
    uc = UC(prolatio=(1, 1, 1), pfields={'amp': Bind(random.random)})
    heard = _amps(uc)
    assert _amps(scale(uc)) == heard
    assert _amps(uc.copy()) != heard                     # a copy is a new performance


@SCALES
def test_scaling_does_not_run_a_rule_that_is_waiting_for_its_field(scale):
    uc = UC(prolatio=(1, 1), pfields={'freq': Bind.mfield('chord', map=lambda v: v * 2)})
    slow = scale(uc)
    for u in (uc, slow):
        u.set_mfields(u._rt.root, chord=200)
        u.set_mfields(u._rt.leaf_nodes[1], chord=300)
        assert [e.pfields['freq'] for e in u] == [400, 600]


@pytest.mark.parametrize('cls', [UT, UC])
def test_a_deep_copy_never_serves_the_table_of_its_source(cls):
    unit = cls(prolatio=(1, 1, 1, 1))
    for _ in range(5):
        unit.make_rest(unit._rt.leaf_nodes[1])
        unit.make_sounding(unit._rt.leaf_nodes[1])
    assert len(unit.events) == 4
    for further_edits in range(50):                      # some number brings it level with the source
        twin = copy.deepcopy(unit)
        twin.subdivide(twin._rt.leaf_nodes[0], (1, 1))
        for _ in range(further_edits):
            twin._rt._invalidate_caches()
        assert len(twin.events) == 5
    assert len(unit.events) == 4


def test_the_parameter_snapshot_shows_one_tree():
    uc = UC(tempus='2/2', prolatio=(2, 1, 2))
    uc._rt.add_child(uc._rt.root, proportion=7)
    assert uc.pt.group.S == (2, 1, 2, 7) and len(uc.pt.leaf_nodes) == 4
