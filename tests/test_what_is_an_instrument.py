"""Something that cannot sound is refused where it is assigned.

Docket: RETRO-7 (a number was accepted and played the default synth), RETRO-20
(an ensemble's family list was called with a note).
"""

import pytest

from klotho.thetos import CompositionalUnit as UC, Ensemble
from klotho.thetos.parameters import ParameterTree
from klotho.topos import Pattern


@pytest.mark.parametrize('number', [1005, 0, True, 2.5])
def test_a_number_is_not_an_instrument(number):
    uc = UC(prolatio=(1, 1))
    leaf = uc._rt.leaf_nodes[0]
    for assign in (lambda: uc.set_instrument(leaf, number),
                   lambda: uc._rt.set_instrument(leaf, number),
                   lambda: uc.set(leaf, inst=number),
                   lambda: uc.set_instrument(uc.leaves, Pattern([number])),
                   lambda: UC(prolatio=(1,), inst=number),
                   lambda: ParameterTree(1, (1, 1)).set_instrument(0, number)):
        with pytest.raises(TypeError, match='not a usable instrument'):
            assign()
    assert uc.get_instrument(leaf) is None


def test_the_family_list_of_an_ensemble_is_refused_with_the_way_to_write_it():
    ens = Ensemble()
    uc = UC(prolatio=(1, 1))
    with pytest.raises(TypeError, match=r'ens\.drums\.pick'):
        uc.set_instrument(uc.leaves, ens.family)
