"""Empty and mismatched input to Group, its helpers and the pattern verbs."""
import pytest

from klotho.chronos import RhythmTree
from klotho.topos.collections.patterns import (
    alternate_sequence, autoref, nested_chain, pair_adjacent, permute_list, substitute)
from klotho.topos.graphs.trees import Group, refactor_children, rotate_children


@pytest.mark.parametrize("bad", [(4,), (), [4], [], (4, (1, (2,))), (4, (1, ()))])
def test_a_group_without_its_two_parts_is_refused_by_name(bad):
    with pytest.raises(ValueError, match=r"\(D, S\)"):
        Group(bad)


def test_the_refusal_shows_the_part_that_is_wrong():
    with pytest.raises(ValueError) as info:
        Group((4, (1, (2,))))
    assert '(2,)' in str(info.value)


def test_a_pair_is_unchanged():
    g = Group((4, (1, (2, (1, 1)))))
    assert (g.D, g.S) == (4, (1, (2, (1, 1))))
    assert isinstance(g.S[1], Group)
    assert Group((4, ())).S == ()
    assert Group([4, (1, 1)]) == (4, (1, 1))


@pytest.mark.parametrize("preserve_signs", [False, True])
@pytest.mark.parametrize("n", [-1, 0, 1, 5])
def test_rotating_nothing_is_nothing(preserve_signs, n):
    assert rotate_children((), n, preserve_signs) == ()
    assert rotate_children(((), ()), n, preserve_signs) == ((), ())
    assert permute_list((), n, preserve_signs) == ()


def test_permuting_an_empty_list_keeps_its_type():
    assert permute_list([], 1) == []


@pytest.mark.parametrize("verb", [nested_chain, alternate_sequence, substitute, pair_adjacent, autoref])
def test_every_pattern_verb_answers_an_empty_input_with_an_empty_tuple(verb):
    assert verb(()) == ()
    assert verb([]) == ()


@pytest.mark.parametrize("verb", [nested_chain, alternate_sequence, substitute])
def test_an_empty_pattern_is_still_not_a_rhythm(verb):
    with pytest.raises(ValueError, match="empty"):
        RhythmTree(subdivisions=verb(()))


@pytest.mark.parametrize("factors, given", [
    ((1, 2), 2), ((1, 2, 3, 4), 4), ((), 0), ([1, 2, 3, 4], 4), (iter((1, 2)), 2)])
def test_refilling_with_another_number_of_values_is_refused(factors, given):
    with pytest.raises(ValueError) as info:
        refactor_children((3, (2, 1)), factors)
    msg = str(info.value)
    assert '3' in msg and str(given) in msg and 'factors' in msg


def test_an_empty_structure_takes_no_values():
    assert refactor_children((), ()) == ()
    with pytest.raises(ValueError):
        refactor_children((), (1,))


def test_refilling_with_the_right_number_is_unchanged():
    assert refactor_children((3, (2, 1), 4), (10, 20, 30, 40)) == (10, (20, 30), 40)
    assert refactor_children((3, (2, 1)), [7, 8, 9]) == (7, (8, 9))
    assert refactor_children((3, (2, 1)), iter((7, 8, 9))) == (7, (8, 9))
