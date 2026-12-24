"""Sending a note to another track or loudspeaker cuts a slur or a control
envelope across it, whichever door the write goes through.

Docket: AUD-51, SLUR-A7.
"""

import pytest

from klotho.dynatos import Envelope
from klotho.thetos import CompositionalUnit as UC

DOORS = {
    'unit': lambda uc, n, **kw: uc.set_mfields(n, **kw),
    'set': lambda uc, n, **kw: uc.set(n, **kw),
    'tree': lambda uc, n, **kw: uc._rt.set_mfields(n, **kw),
}


def _slurs(uc):
    return sorted(tuple(spec['leaf_nodes']) for spec in uc._slur_specs.values())


@pytest.mark.parametrize('door', DOORS)
@pytest.mark.parametrize('field, value', [('group', 'perc'), ('speaker', 17)])
def test_every_door_cuts_the_slur_and_the_control_envelope(door, field, value):
    uc = UC(tempus='4/4', prolatio=((1, (1, 1)), (1, (1, 1))), bpm=60)
    a, b, c, d = uc._rt.leaf_nodes
    second_half = uc._rt.parent(c)
    uc.apply_slur(node=uc._rt.root)
    uc.apply_envelope(Envelope([0, 1], times=[1]), 'amp', node=uc._rt.root, control=True)
    DOORS[door](uc, second_half, **{field: value})
    assert _slurs(uc) == [(a, b), (c, d)]
    assert [e['target_nodes'] for e in uc.resolved_control_envelopes()] == [[a, b], [c, d]]
    assert [e.pfields['amp'] for e in uc] == [0, 0.25, 0.5, 0.75]


def test_another_meta_field_cuts_nothing():
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1))
    uc.apply_slur(node=uc._rt.root)
    uc._rt.set_mfields(uc._rt.leaf_nodes[2], strum=0.2)
    assert len(_slurs(uc)) == 1


def test_splitting_a_routed_note_keeps_its_slur_whole():
    uc = UC(tempus='4/4', prolatio=(1, 1), mfields={'group': 'strings'})
    uc.apply_slur(node=uc._rt.root)
    uc.subdivide(uc._rt.leaf_nodes[0], (1, 1))
    assert _slurs(uc) == [tuple(uc._rt.leaf_nodes)]


def test_moving_every_note_to_one_track_keeps_the_slur():
    for move in (lambda uc: uc.set_mfields(uc.leaves, group='perc'), _move_in_a_batch):
        uc = UC(tempus='4/4', prolatio=(1, 1, 1))
        uc.apply_slur(node=uc._rt.root)
        move(uc)
        assert _slurs(uc) == [tuple(uc._rt.leaf_nodes)]


def _move_in_a_batch(uc):
    with uc._rt.batch_writes():
        for n in uc._rt.leaf_nodes:
            uc._rt.set_mfields(n, group='perc')


def test_a_batch_that_leaves_two_tracks_cuts_once_at_the_end():
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1))
    a, b, c, d = uc._rt.leaf_nodes
    uc.apply_slur(node=uc._rt.root)
    with uc._rt.batch_writes():
        uc._rt.set_mfields(c, group='perc')
        uc._rt.set_mfields(d, group='perc')
    assert _slurs(uc) == [(a, b), (c, d)]


def test_an_error_inside_a_batch_does_not_leave_a_slur_across_two_tracks():
    uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1))
    a, b, c, d = uc._rt.leaf_nodes
    uc.apply_slur(node=uc._rt.root)
    with pytest.raises(KeyError):
        with uc._rt.batch_writes():
            uc._rt.set_mfields(c, group='perc')
            raise KeyError
    assert _slurs(uc) == [(a, b)]
