"""Units on the desk, and the mistakes nothing used to say a word about."""
import math
import warnings
from pathlib import Path

import pytest

from klotho.dynatos import Envelope as Env
from klotho.thetos import (
    CompositionalUnit as UC, Parallel, Score, SynthDefFX as FX, dry, over, pre,
)
from klotho.types import amplitude, cent, decibel, frequency, midi, midicent
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_animation_events, convert_score_to_sc_events,
)
from tests.desk_render import HAS_NODE, HAS_SCSYNTH, render

# 10 ** (dB / 20)
MINUS_6, PLUS_6 = 0.5011872336272722, 1.9952623149688795


def unit():
    return UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
              inst='kl_tri')


def lead(**kw):
    s = Score()
    s.track('lead')
    s.add(unit(), name='verse', track='lead')
    s.append(unit(), name='chorus', track='lead')
    return s.track('lead', **kw)


def desk(s):
    return convert_score_to_sc_events(s)['meta']['mixer']


def table(s):
    """The first and last value of the only curve."""
    p = convert_score_to_sc_events(s)['control_data']
    assert len(p['descriptors']) == 1
    return p['buffer'][0], p['buffer'][p['descriptors'][0]['numFrames'] - 1]


@pytest.fixture
def silent():
    """Fail on any warning."""
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        yield


def notices(call):
    with warnings.catch_warnings(record=True) as got:
        warnings.simplefilter('always')
        call()
    return got


# --- Parallel without its brackets ------------------------------------------

@pytest.mark.parametrize('make', [
    lambda f, g: Parallel(dry, f),
    lambda f, g: Parallel(dry, (0.4, f)),
    lambda f, g: Parallel(dry, (0.4, [f, g])),
    lambda f, g: Parallel(dry, f, g),
    lambda f, g: Parallel(f, g, mix=0.3),
    lambda f, g: Parallel(f, dry),
])
def test_parallel_without_brackets(make):
    with pytest.raises(TypeError, match=r"square brackets: "
                                        r"Parallel\(\[dry, \(0.4, effect\)\]\)"):
        make(FX('kl_comp'), FX('kl_lpf'))


def test_parallel_takes_the_mix_in_second_place():
    for mix in (0.3, Env([0, 1]), [0.2, over(Env([0, 1]), 'verse')],
                lambda t: math.sin(t) ** 2):
        assert Parallel(FX('kl_comp'), mix).mix is not None
