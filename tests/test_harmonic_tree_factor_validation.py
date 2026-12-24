"""A HarmonicTree factor is a finite number other than 0.

Every door that writes a factor refuses a bad one by name and leaves the tree
as it was. Fractions and floats are inharmonic partials and stay accepted. A
negative factor has no reduced ratio, so a tree with an equave refuses it.
"""
from fractions import Fraction as F

import numpy as np
import pytest

from klotho.tonos import Pitch, Spectrum
from klotho.tonos.systems.harmonic_trees import HarmonicTree
from klotho.topos.graphs.trees import Tree


BAD = [0, 0.0, F(0), float('nan'), float('inf'), -float('inf'), '2', None, True, 1j]


def _state(ht):
    return (ht.group, ht.harmonics, ht.ratios, {n: dict(ht[n]) for n in ht.nodes}, list(ht.edges))


@pytest.mark.parametrize("bad", BAD, ids=repr)
@pytest.mark.parametrize("equave", [None, 2])
@pytest.mark.parametrize("where", ['root', 'leaf', 'branch', 'deep'])
def test_the_constructor_refuses_by_name(bad, equave, where):
    args = {'root': (bad, (3, 5)), 'leaf': (1, (3, bad)),
            'branch': (1, (3, (bad, (1, 3)))), 'deep': (1, (3, (5, (1, bad))))}[where]
    with pytest.raises((ValueError, TypeError), match="factor") as info:
        HarmonicTree(*args, equave=equave)
    assert repr(bad) in str(info.value)


DOORS = {
    'set_node_data': lambda h, f: h.set_node_data(2, factor=f),
    'add_child': lambda h, f: h.add_child(h.root, factor=f),
    'insert_child': lambda h, f: h.insert_child(h.root, 0, factor=f),
    'replace_node': lambda h, f: h.replace_node(2, factor=f),
}


@pytest.mark.parametrize("door", DOORS)
@pytest.mark.parametrize("bad", BAD + [-2], ids=repr)
def test_a_refused_edit_leaves_the_tree_as_it_was(door, bad):
    ht = HarmonicTree(1, (3, 5, 7), equave=2)
    before = _state(ht)
    with pytest.raises((ValueError, TypeError), match="factor"):
        DOORS[door](ht, bad)
    assert _state(ht) == before


@pytest.mark.parametrize("edit", [
    lambda h: h.add_child(h.root), lambda h: h.insert_child(h.root, 0), lambda h: h.replace_node(2),
])
def test_a_node_without_a_factor_is_refused(edit):
    ht = HarmonicTree(1, (3, 5, 7), equave=2)
    before = _state(ht)
    with pytest.raises(ValueError, match="factor"):
        edit(ht)
    assert _state(ht) == before


@pytest.mark.parametrize("donor", [HarmonicTree(1, (3, -2)), Tree(1, (3, 2))], ids=['negative', 'labels'])
@pytest.mark.parametrize("edit", [
    lambda h, d: h.add_subtree(h.root, d), lambda h, d: h.graft_subtree(2, d),
    lambda h, d: h.graft_subtree(2, d, mode='adopt'),
], ids=['add', 'graft', 'adopt'])
def test_a_donor_with_an_unusable_factor_is_refused_before_it_is_copied(donor, edit):
    ht = HarmonicTree(1, (3, 5, 7), equave=2)
    before = _state(ht)
    with pytest.raises(ValueError, match="factor"):
        edit(ht, donor)
    assert _state(ht) == before


def test_a_negative_factor_with_an_equave_names_the_way_to_write_an_undertone():
    with pytest.raises(ValueError) as info:
        HarmonicTree(1, (3, -2), equave=2)
    msg = str(info.value)
    assert 'factor -2' in msg and 'Fraction(1, 2)' in msg
    # The remedy: 1/2 of 3 is the partial 3/2, already inside (1/2, 2).
    assert HarmonicTree(3, (F(1, 2),), equave=2).ratios == (F(3, 2),)


def test_a_negative_factor_without_an_equave_is_still_kept():
    # What it means (the undertone 1/n, or a signed number) is not settled.
    assert HarmonicTree(1, (2, -2)).harmonics == (2, -2)
    assert HarmonicTree(1, (2, -1.5)).harmonics == (2, -1.5)


@pytest.mark.parametrize("factor, ratio", [
    (5, F(5, 4)), (np.int64(5), F(5, 4)), (F(5, 2), F(5, 4)),
    (2.5, F(5, 4)), (np.float32(2.5), F(5, 4)), (np.float64(2.5), F(5, 4)),
])
def test_every_real_number_is_a_factor(factor, ratio):
    ht = HarmonicTree(1, (3, factor), equave=2)
    assert ht.harmonics == (3, factor)
    assert ht.ratios == (F(3, 2), ratio)


def test_a_spectrum_with_inharmonic_partials_is_unchanged():
    s = Spectrum(Pitch('A2'), [1, 2.76, F(27, 5)])
    assert s.partials == (1, 2.76, F(27, 5))
    assert s.freqs == pytest.approx((110.0, 303.6, 594.0))


def test_the_other_edits_still_work():
    ht = HarmonicTree(1, (3, 5, 7), equave=2)
    ht.set_node_data(2, factor=11)
    ht.graft_subtree(3, HarmonicTree(7, (F(1, 2), 2)))
    ht.add_subtree(ht.root, HarmonicTree(13, (1, 3)))
    assert ht.harmonics == (3, 11, F(7, 2), 14, 13, 39)
