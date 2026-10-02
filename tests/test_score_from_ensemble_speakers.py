"""``Score.from_ensemble(ensemble, speakers=...)``: a family track can be spatial.

Before this, a family-tracked Ensemble could not be spatial at all.  The
two ways round it both failed (measured 2026-10-01, recon-klotho probes D
and E):

* ``from_ensemble(ens)`` and then a voice with ``speaker=1`` -- refused:
  *"track 'sp' ... has no speaker array"*.  The family track exists, and
  there is no second ``track()`` call allowed to add the array to it.
* ``track('sp', speakers=PAV)`` and then ``from_ensemble(ens)`` -- refused:
  *"Track 'sp' already exists"*.

So ``from_ensemble`` takes the array itself and declares it on every family
track it creates (one array shared, or a dict choosing per family).
Ungrouped members route to ``main``, whose array is declared the way it
always was: ``score.track('main', speakers=...)``.
"""

from pathlib import Path

import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.thetos import SpeakerArray
from klotho.thetos.composition.score import Score
from klotho.thetos.instruments.ensemble import Ensemble
from klotho.thetos.instruments.synthdef import SynthDefFX, SynthDefInstrument
from klotho.topos.collections.sequences import Pattern
from klotho.utils.playback.supersonic import registry
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_events,
)

_PROBE_DIR = Path(__file__).parent / 'fixtures' / 'synthdefs'
MONO = 'spatial_probe_mono'
FX4 = 'spatial_probe_fx4'


@pytest.fixture(autouse=True)
def _probe_defs():
    registry.register_compiled_file(_PROBE_DIR / f'{MONO}.scsyndef',
                                    kind='inst')
    registry.register_compiled_file(_PROBE_DIR / f'{FX4}.scsyndef', kind='fx')
    try:
        yield
    finally:
        registry.clear_runtime()


def quad(name='QUAD'):
    return SpeakerArray.grid(cols=2, rows=2, col_spacing=50.0,
                             row_spacing=60.0, name=name)


def point(name):
    return SynthDefInstrument(name=name, defName=MONO,
                              pfields={'amp': 0.1, 'freq': 440.0,
                                       'duration': 1.0, 'out': 0})


def ensemble():
    return Ensemble('pav', families={'arr': [point('p1'), point('p2')],
                                     'dry': [point('d1')]})


def lanes_of(payload):
    return [(e.get('group'), e.get('speaker'), e.get('speakerLane'))
            for e in payload['events'] if e['type'] == 'new']


class TestOneArrayForEveryFamily:
    def test_every_family_track_declares_the_array(self):
        s = Score().from_ensemble(ensemble(), speakers=quad())
        assert s.tracks['arr']['labels'] == (1, 2, 3, 4)
        assert s.tracks['dry']['labels'] == (1, 2, 3, 4)
        assert s.tracks['arr']['lanes'] == {1: 0, 2: 1, 3: 2, 4: 3}

    def test_a_family_voice_routes_through_its_family_lane(self):
        """Recon probe D, the failure this exists to remove.  The member
        came from the family view so it auto-tags group='arr'; the
        array on 'arr' resolves the labels 1..4 to lanes 0..3."""
        ens = ensemble()
        s = Score().from_ensemble(ens, speakers=quad())
        uc = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=120)
        uc.set(uc.leaves, inst=ens.arr['p1'], speaker=Pattern([1, 2, 3, 4]))
        s.add(uc, name='x')
        assert lanes_of(convert_score_to_sc_events(s)) == [
            ('arr', 1, 0), ('arr', 2, 1), ('arr', 3, 2), ('arr', 4, 3)]

    def test_a_labels_only_sequence_is_accepted(self):
        s = Score().from_ensemble(ensemble(), speakers=['FL', 'FR', 'RL', 'RR'])
        assert s.tracks['arr']['labels'] == ('FL', 'FR', 'RL', 'RR')
        assert s.tracks['arr']['speakers'] is None

    def test_chaining_still_returns_self(self):
        s = Score()
        assert s.from_ensemble(ensemble(), speakers=quad()) is s

    def test_without_speakers_nothing_changes(self):
        s = Score().from_ensemble(ensemble())
        assert s.tracks['arr']['labels'] is None
        assert s.tracks['dry']['labels'] is None


class TestPerFamilyChoice:
    def test_a_dict_declares_only_the_families_it_names(self):
        s = Score().from_ensemble(ensemble(), speakers={'arr': quad()})
        assert s.tracks['arr']['labels'] == (1, 2, 3, 4)
        assert s.tracks['dry']['labels'] is None

    def test_an_unknown_family_in_the_dict_is_refused(self):
        with pytest.raises(ValueError) as e:
            Score().from_ensemble(ensemble(), speakers={'strings': quad()})
        msg = str(e.value)
        assert 'strings' in msg
        assert 'arr' in msg and 'dry' in msg


class TestRefusals:
    def test_an_ensemble_with_no_families_cannot_take_an_array(self):
        """Nothing to declare it on: a silent no-op would leave the
        composer believing the rig was declared."""
        ens = Ensemble('solo', ungrouped=[point('s')])
        with pytest.raises(ValueError) as e:
            Score().from_ensemble(ens, speakers=quad())
        msg = str(e.value)
        assert 'no families' in msg
        assert "track('main'" in msg

    def test_a_bare_count_is_refused_the_way_track_refuses_it(self):
        with pytest.raises(ValueError, match='ambiguous'):
            Score().from_ensemble(ensemble(), speakers=4)


class TestInsertsStillCompose:
    def test_family_inserts_are_copied_beside_the_array(self):
        ens = ensemble()
        fx = SynthDefFX(FX4)
        ens.set_inserts('arr', [fx])
        s = Score().from_ensemble(ens, speakers=quad())
        (ins,) = s.tracks['arr']['inserts']
        assert ins.defName == FX4
        assert ins.uid != fx.uid
        assert s.tracks['arr']['labels'] == (1, 2, 3, 4)

    def test_a_stereo_insert_on_a_quad_family_is_refused(self):
        """The width check is Score.track's and is not bypassed by the
        ensemble route: a 2-in/2-out effect cannot carry a 4-wide chain."""
        ens = ensemble()
        ens.set_inserts('arr', [SynthDefFX('kl_reverb')])
        with pytest.raises(ValueError, match='kl_reverb'):
            Score().from_ensemble(ens, speakers=quad())
