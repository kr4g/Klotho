"""A time signature cannot be a float or have no length, can key a dict, and
reduces exactly.

Docket: TEMPUS-3, CAND-136, CAND-150 (``tempus=6/8`` is 0.75 by the time
Klotho sees it), RETRO-8 (``'0/4'``), RETRO-28 (hash), AUD-87 (``reduced``).
"""

from fractions import Fraction

import pytest

from klotho.chronos import Meas, RhythmTree as RT, TemporalUnit as UT
from klotho.chronos.temporal_units.algorithms import modulate_tempus
from klotho.thetos import CompositionalUnit as UC

DOORS = [
    ('tempus', lambda m: UT(tempus=m, prolatio=(1, 1))),
    ('tempus', lambda m: UC(tempus=m, prolatio=(1, 1))),
    ('meas', lambda m: RT(meas=m, subdivisions=(1, 1))),
    ('tempus', lambda m: modulate_tempus(UT(tempus='4/4', prolatio=(1, 1)), 1, m)),
]
each_door = pytest.mark.parametrize('name, build', DOORS,
                                    ids=['UT', 'UC', 'RT', 'modulate_tempus'])


@each_door
@pytest.mark.parametrize('unquoted', [6 / 8, 4 / 4, 2.0])
def test_an_unquoted_signature_is_refused_and_the_message_shows_the_spelling(name, build, unquoted):
    with pytest.raises(TypeError, match=f"{name}='6/8'"):
        build(unquoted)


@each_door
@pytest.mark.parametrize('empty', ['0/4', Fraction(0), 0, Meas(0, 8)])
def test_a_bar_of_no_length_is_refused(name, build, empty):
    with pytest.raises(ValueError, match=f'{name} cannot have a numerator of zero'):
        build(empty)


@each_door
@pytest.mark.parametrize('negative', ['-4/4', Fraction(-3, 4), Meas(4, -4), -1])
def test_a_negative_bar_is_refused_and_the_message_shows_a_rest(name, build, negative):
    # A RhythmTree read it as a bar of rests and a TemporalUnit as a bar of
    # notes (TEMPUS-2): silence belongs in the proportions.
    with pytest.raises(ValueError, match=rf"{name} cannot be negative.*\(-1,\)"):
        build(negative)


@pytest.mark.parametrize('written, spelling', [
    ('6/8', '6/8'), (Meas(6, 8), '6/8'), (Fraction(3, 4), '3/4'), (1, '1/1'), ('4//4', '4/4'),
])
def test_every_exact_spelling_still_builds(written, spelling):
    assert str(UT(tempus=written, prolatio=(1, 1)).tempus) == spelling
    assert str(RT(meas=written, subdivisions=(1, 1)).meas) == spelling


def test_a_signature_can_key_a_dict():
    tempi = {Meas('4/4'): 'march', Meas('2/2'): 'cut', Meas('3/4'): 'waltz'}
    assert len(tempi) == 3                       # 4/4 and 2/2 are not equal, so both stay
    assert tempi[Meas(4, 4)] == 'march'
    assert tempi[Fraction(3, 4)] == 'waltz'      # equal to Meas('3/4'), so it must find it


@pytest.mark.parametrize('meas, other', [
    (Meas(3, 4), Fraction(3, 4)), (Meas(4, 4), 1), (Meas(8, 4), 2), (Meas(3, 4), 0.75),
    (Meas(4, 4), Meas('4/4')),
])
def test_equal_values_hash_equal(meas, other):
    assert meas == other
    assert hash(meas) == hash(other)


@pytest.mark.parametrize('meas, lowest', [
    (Meas(3, 7_000_000), (3, 7_000_000)),            # already lowest; used to become 0/1
    (Meas(6, 14_000_000), (3, 7_000_000)),
    (Meas(3, 10 ** 40), (3, 10 ** 40)),              # no cap, however large
    (Meas(6, 8), (3, 4)), (Meas(4, 4), (1, 1)),
])
def test_reduced_is_exact(meas, lowest):
    r = meas.reduced()
    assert (r.numerator, r.denominator) == lowest


@pytest.mark.parametrize('written', ['-4/-4', Meas(-4, -4)])
def test_two_minus_signs_are_a_plain_signature(written):
    from klotho.chronos import TemporalUnit, RhythmTree
    ut = TemporalUnit(tempus=written, prolatio=(1, 1), bpm=60)
    assert [e.start for e in ut] == [0, 2] and ut.duration == 4
    assert str(ut.tempus) == '4/4' == str(RhythmTree(meas=written, subdivisions=(1,)).meas)
