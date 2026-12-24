"""``apply_envelope`` says which argument is wrong, before writing anything.

Docket: CAND-161 (positional options), CAND-8 (a tuple of fields), WARN-9 (no
envelope).
"""

import pytest

from klotho.dynatos import Envelope
from klotho.thetos import CompositionalUnit as UC

LINE = Envelope([0, 1])


def _uc():
    return UC(tempus='4/4', prolatio=(1, 1), bpm=60)


@pytest.mark.parametrize('fields', [['amp', 'pan'], ('amp', 'pan')])
def test_several_fields_in_a_list_or_a_tuple(fields):
    uc = _uc()
    uc.apply_envelope(LINE, fields, node=uc._rt.root)
    assert [(e.pfields['amp'], e.pfields['pan']) for e in uc] == [(0, 0), (0.5, 0.5)]


@pytest.mark.parametrize('control', [False, True])
@pytest.mark.parametrize('envelope, fields, kind, message', [
    (None, 'amp', TypeError, 'envelope must be an Envelope'),
    ([0, 1], 'amp', TypeError, 'envelope must be an Envelope'),
    ('amp', LINE, TypeError, 'envelope must be an Envelope'),
    (LINE, None, TypeError, 'pfields must be a name'),
    (LINE, ['amp', 3], TypeError, 'pfields must be a name'),
    (LINE, [], ValueError, 'at least one pfield'),
    (LINE, {'amp', 'pan'}, TypeError, 'pfields must be a name'),      # a set has no order
])
def test_the_wrong_argument_is_named_and_nothing_is_written(envelope, fields, kind, message, control):
    uc = _uc()
    with pytest.raises(kind, match=message):
        uc.apply_envelope(envelope, fields, node=uc._rt.root, control=control)
    with pytest.raises(kind, match=message):
        uc.leaves.apply_envelope(envelope, fields, control=control)
    assert [e.pfields for e in uc] == [{}, {}]


def test_options_are_given_by_name():
    # Swapped, two whole numbers in a row would be taken in silence.
    uc = _uc()
    with pytest.raises(TypeError, match='positional'):
        uc.apply_envelope(LINE, 'amp', uc._rt.root, 0, 1)
