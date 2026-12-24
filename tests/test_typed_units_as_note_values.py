"""A pitch in MIDI numbers or a level in decibels reaches the synth as hertz and
as gain.

Found in review: ``amp=decibel(-12)`` was sent as an amplitude of -12, and
``freq=midi(69)`` as 69 Hz (scouting note CAND-85). Expected values: A4 is MIDI
69 and 440 Hz; -20 dB is a gain of a tenth.
"""

import pytest

from klotho.dynatos.types import amplitude, decibel, velocity
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos.parameters.bind import Bind
from klotho.tonos.types import cent, frequency, midi, midicent, ratio
from klotho.topos import Pattern

DOORS = {
    'built': lambda **kw: UC(prolatio=(1, 1), pfields=kw),
    'set_pfields': lambda **kw: (lambda uc: (uc.set_pfields(uc._rt.root, **kw), uc)[1])(UC(prolatio=(1, 1))),
    'set': lambda **kw: (lambda uc: (uc.set(uc.leaves, **kw), uc)[1])(UC(prolatio=(1, 1))),
    'function': lambda **kw: UC(prolatio=(1, 1), pfields={k: (lambda v=v: v) for k, v in kw.items()}),
    'pattern': lambda **kw: UC(prolatio=(1, 1), pfields={k: Pattern([v]) for k, v in kw.items()}),
    'bind': lambda **kw: UC(prolatio=(1, 1), pfields={k: Bind(lambda v=v: v) for k, v in kw.items()}),
}
each_door = pytest.mark.parametrize('door', DOORS)


@each_door
@pytest.mark.parametrize('field, unit, number', [
    ('freq', midi(69), 440), ('freq', midicent(6900), 440), ('freq', frequency(441.5), 441.5),
    ('amp', decibel(-20), 0.1), ('amp', decibel(0), 1), ('amp', amplitude(0.3), 0.3),
    ('cutoff', frequency(900), 900),
])
def test_a_unit_arrives_as_the_number_the_synth_expects(door, field, unit, number):
    for event in DOORS[door](**{field: unit}):
        assert type(event.pfields[field]) in (int, float)
        assert event.pfields[field] == pytest.approx(number)


def test_several_values_in_one_unit_are_a_chord():
    uc = UC(prolatio=(1,), pfields={'freq': midi([57, 69])})
    assert uc.leaves[0].pfields['freq'] == pytest.approx((220, 440))
    uc = UC(prolatio=(1,), pfields={'freq': (midi(57), 330, 'A4')})
    low, middle, high = uc.leaves[0].pfields['freq']
    assert (low, middle, high.freq) == pytest.approx((220, 330, 440))


@each_door
@pytest.mark.parametrize('field, unit, kind', [
    ('freq', cent(700), 'cent'), ('freq', ratio('3/2'), 'ratio'), ('freq', decibel(-3), 'decibel'),
    ('amp', frequency(440), 'frequency'), ('amp', velocity(100), 'velocity'),
])
def test_a_unit_that_cannot_be_one_is_refused(door, field, unit, kind):
    with pytest.raises(TypeError, match=f'{field} cannot be given in {kind}'):
        list(DOORS[door](**{field: unit}))[0].pfields
