"""An edit that drops a control envelope says so at the line that made the edit,
whichever door it went through.

Docket: WARN-1. The warning pointed into Klotho's own tree code, where Python's
default filter shows it once per session.
"""

import pytest

from klotho.dynatos import Envelope
from klotho.thetos import CompositionalUnit as UC


@pytest.mark.parametrize('edit', [
    lambda uc, n: uc.remove_subtree(n), lambda uc, n: uc._rt.remove_subtree(n),
    lambda uc, n: uc.prune(n), lambda uc, n: uc._rt.prune(n), lambda uc, n: uc.make_rest(n)],
    ids=['remove', 'remove on the tree', 'prune', 'prune on the tree', 'silence'])
def test_the_warning_points_at_the_edit(edit):
    uc = UC(tempus='4/4', prolatio=((2, (1, 1)), 1, 1))
    group = uc._rt.successors(uc._rt.root)[0]
    uc.apply_envelope(Envelope([0, 1]), 'amp', node=group, control=True)
    with pytest.warns(RuntimeWarning, match='Control envelope removed') as said:
        edit(uc, group)
    assert [w.filename for w in said] == [__file__]
