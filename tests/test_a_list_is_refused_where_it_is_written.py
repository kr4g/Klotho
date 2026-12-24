"""A list as a parameter value is refused by the line that writes it.

It says neither "together" (a tuple) nor "one after another" (a Pattern). It
used to be stored, shown in the event table, and refused only at playback as
"SC event [0]", far from the line that wrote it.
"""

import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.topos.collections import Pattern

DOORS = {
    'set': lambda v: _uc().leaves.set(amp=v),
    'set_pfields': lambda v: _uc().set_pfields(1, amp=v),
    'built with it': lambda v: UC(prolatio=(1, 1), pfields={'amp': v}),
    'from a function': lambda v: _uc().leaves.set_pfields(amp=lambda c: v),
}


def _uc():
    return UC(prolatio=(1, 1))


@pytest.mark.parametrize('door', DOORS)
@pytest.mark.parametrize('value', [[0.1, 0.2], [], (0.1, [0.2, 0.3])])
def test_a_list_is_refused_and_both_remedies_are_named(door, value):
    with pytest.raises(TypeError, match=r"got a list for 'amp'; use a tuple .* or Pattern"):
        DOORS[door](value)


def test_the_two_remedies():
    uc = _uc()
    uc.leaves.set(amp=(0.1, 0.2))
    assert [e.pfields['amp'] for e in uc] == [(0.1, 0.2)] * 2
    uc.leaves.set(amp=Pattern([0.1, 0.2]))
    assert [e.pfields['amp'] for e in uc] == [0.1, 0.2]


def test_a_list_is_fine_as_a_meta_field():
    uc = _uc()
    uc.set_mfields(uc._rt.root, words=['a', 'b'])
    assert next(iter(uc)).mfields['words'] == ['a', 'b']
