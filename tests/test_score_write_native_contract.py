"""The ``Score.write`` file as the native SuperCollider player reads it.

``Score.write`` serializes the SAME payload ``play(score)`` auditions, so
everything spatial is already in it.  What a NATIVE consumer additionally
needs, and the browser never did, is written here and only here:

* ``meta.blockSize`` -- the control-envelope block size (the browser gets
  it in ``control_data``, which the file does not carry).
* ``meta.defNames`` -- every defName the file uses, events and inserts,
  sorted, so the player can preflight its ``.scsyndef`` directory and
  refuse a missing def instead of ``Synth``-ing nothing in silence.
* ``meta.defs`` -- per def, what the registry knows: ``kind``, ``gate``
  (so ``releaseAfter`` can become ``/n_set gate 0`` on a gated def and
  nothing on a one-shot), ``ins`` and ``outs``.
* ``meta.samples`` -- only when a ``buf*`` pfield names a sample: the WAV
  is written beside the JSON and this says where.

These keys are added by ``Score.write`` and NOT by the converter, so the
``play(score)`` payload -- which the parity oracles pin -- is untouched.

Every expected value below is hand-derived: the lanes from the grid's
column-major labels 1..24, the widths from the array, ``gate``/``outs``
from the probe SynthDef sources in ``fixtures/synthdefs/spatial_probe_build.py``
and from ``assets/io.json`` for the bundled def, ``blockSize`` from the
constructor argument.
"""

import io
import json
import wave
from pathlib import Path

import pytest

import klotho
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos import SpeakerArray
from klotho.thetos.composition.score import Score
from klotho.thetos.instruments.ensemble import Ensemble
from klotho.thetos.instruments.synthdef import SynthDefFX, SynthDefInstrument
from klotho.topos.collections.sequences import Pattern
from klotho.utils.playback.supersonic import registry
from klotho.utils.playback.supersonic.samples import (
    register_sample, unregister_sample,
)

_PROBE_DIR = Path(__file__).parent / 'fixtures' / 'synthdefs'
MONO = 'spatial_probe_mono'     # Out.ar mono, controls out/freq/amp/duration
FX24 = 'spatial_probe_fx24'     # In.ar 24 -> ReplaceOut 24, inBus/outBus/gain
STEREO = 'kl_tri'               # bundled, gated, 0 in / 2 out


def test_the_klotho_under_test_is_this_checkout():
    """AF35-52: a suite can certify a different checkout than the one it
    sits in.  Cheap to assert, expensive to discover afterwards."""
    here = Path(__file__).resolve().parents[1]
    assert Path(klotho.__file__).resolve().is_relative_to(here)


@pytest.fixture(autouse=True)
def _probe_defs():
    registry.register_compiled_file(_PROBE_DIR / f'{MONO}.scsyndef',
                                    kind='inst')
    registry.register_compiled_file(_PROBE_DIR / f'{FX24}.scsyndef', kind='fx')
    try:
        yield
    finally:
        registry.clear_runtime()


def pavilion():
    """6 x 4 at 50 x 60 ft, column-major labels 1..24: speaker 7 is the
    top of column 2 (lane 6), speaker 24 the last (lane 23)."""
    return SpeakerArray.grid(cols=6, rows=4, col_spacing=50.0,
                             row_spacing=60.0, name='PAVILION')


def write(score, tmp_path, name='piece.json'):
    out = tmp_path / name
    score.write(str(out))
    return json.loads(out.read_text()), out


@pytest.fixture
def written(tmp_path):
    """The 24-wide round trip: main declares the rig, a family track shares
    the same array object, a 24-wide insert sits on the family, four point
    sources at 1/7/13/24 and one 2-out voice at 23."""
    pav = pavilion()
    ens = Ensemble('pav', families={'sp': [
        SynthDefInstrument.from_manifest(MONO, name='point'),
        SynthDefInstrument.from_manifest(STEREO, name='pair'),
    ]})
    ens.set_inserts('sp', [SynthDefFX(FX24)])

    s = Score(block_size=256)
    s.track('main', speakers=pav)
    s.from_ensemble(ens, speakers=pav)

    points = UC(tempus='4/4', prolatio=(1, 1, 1, 1), beat='1/4', bpm=120)
    points.set(points.leaves, inst=ens.sp['point'],
               speaker=Pattern([1, 7, 13, 24]))
    s.add(points, name='points', at=0.0)

    pair = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=120)
    pair.set(pair.leaves, inst=ens.sp['pair'], speaker=23)
    s.add(pair, name='pair', at=2.0)

    data, path = write(s, tmp_path)
    return data


def news(data):
    return [e for e in data['events'] if e['type'] == 'new']


class TestEveryKeyThePlayerReads:
    def test_each_spawn_carries_def_speaker_lane_and_group(self, written):
        rows = [(e['defName'], e['speaker'], e['speakerLane'], e['group'])
                for e in news(written)]
        assert rows == [
            (MONO, 1, 0, 'sp'),
            (MONO, 7, 6, 'sp'),
            (MONO, 13, 12, 'sp'),
            (MONO, 24, 23, 'sp'),
            (STEREO, 23, 22, 'sp'),
        ]

    def test_the_two_out_voice_is_a_point_source(self, written):
        (pair,) = [e for e in news(written) if e['defName'] == STEREO]
        assert pair['pfields']['pan'] == -1.0

    def test_spatial_tracks_and_the_shared_array(self, written):
        spatial = written['meta']['spatial']
        assert spatial['tracks'] == {
            'main': {'array': 'PAVILION', 'width': 24},
            'sp': {'array': 'PAVILION', 'width': 24},
        }
        assert list(spatial['arrays']) == ['PAVILION']
        pav = spatial['arrays']['PAVILION']
        assert pav['width'] == 24
        assert pav['labels'] == list(range(1, 25))
        assert len(pav['positions']) == 24

    def test_groups_and_inserts(self, written):
        assert written['meta']['groups'] == ['sp']
        (ins,) = written['meta']['inserts']['sp']
        assert ins['defName'] == FX24
        assert isinstance(ins['uid'], str) and ins['uid']
        assert ins['args'] == {}

    def test_block_size(self, written):
        assert written['meta']['blockSize'] == 256

    def test_def_names_are_every_def_used_sorted(self, written):
        assert written['meta']['defNames'] == [
            'kl_tri', 'spatial_probe_fx24', 'spatial_probe_mono']

    def test_defs_carry_kind_gate_width_and_mono_safe(self, written):
        """``monoSafe`` is False for all three: nothing here is marked
        (kl_tri is bundled and cannot be; the probes are not 2-out-with-pan)."""
        assert written['meta']['defs'] == {
            'kl_tri': {'kind': 'inst', 'gate': True, 'ins': 0, 'outs': 2,
                       'monoSafe': False},
            'spatial_probe_fx24': {'kind': 'fx', 'gate': False,
                                   'ins': 24, 'outs': 24, 'monoSafe': False},
            'spatial_probe_mono': {'kind': 'inst', 'gate': False,
                                   'ins': 0, 'outs': 1, 'monoSafe': False},
        }

    def test_optional_keys_are_absent_when_unused(self, written):
        assert 'controlEnvelopes' not in written['meta']
        assert 'samples' not in written['meta']

    def test_release_semantics_survive(self, written):
        """``prolatio=(1,)`` is ONE leaf over the whole 4/4 tempus: four
        quarters at 120 bpm, 0.5 s each, so 2.0 s; it starts at the
        item's ``at=2.0``.  The four points before it are 0.5 s apart."""
        (pair,) = [e for e in news(written) if e['defName'] == STEREO]
        assert pair['releaseAfter'] is True
        assert pair['start'] == pytest.approx(2.0)
        assert pair['dur'] == pytest.approx(2.0)
        points = [e['start'] for e in news(written) if e['defName'] == MONO]
        assert points == pytest.approx([0.0, 0.5, 1.0, 1.5])


class TestTheMainWidthRule:
    """main is built at ``max(every declared width, 2)``, declared array or
    not.  The file states only what was declared; the rule is the
    player's to apply, and this pins the inputs it applies it to."""

    def test_main_undeclared_is_absent_and_the_rule_gives_24(self, tmp_path):
        ens = Ensemble('pav', families={'sp': [
            SynthDefInstrument.from_manifest(MONO, name='point')]})
        s = Score().from_ensemble(ens, speakers=pavilion())
        uc = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=120)
        uc.set(uc.leaves, inst=ens.sp['point'], speaker=24)
        s.add(uc, name='x')
        data, _ = write(s, tmp_path)
        tracks = data['meta']['spatial']['tracks']
        assert 'main' not in tracks
        assert tracks == {'sp': {'array': 'PAVILION', 'width': 24}}
        assert max([t['width'] for t in tracks.values()] + [2]) == 24

    def test_a_stereo_insert_on_main_is_refused_at_write(self, tmp_path):
        ens = Ensemble('pav', families={'sp': [
            SynthDefInstrument.from_manifest(MONO, name='point')]})
        s = Score().from_ensemble(ens, speakers=pavilion())
        s.track('main', inserts=[SynthDefFX('kl_reverb')])
        uc = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=120)
        uc.set(uc.leaves, inst=ens.sp['point'], speaker=1)
        s.add(uc, name='x')
        with pytest.raises(ValueError, match='master chain'):
            s.write(str(tmp_path / 'refused.json'))
        assert not (tmp_path / 'refused.json').exists()


class TestEmptyAndStereoScores:
    def test_an_empty_score_still_states_the_contract_keys(self, tmp_path):
        data, _ = write(Score(), tmp_path)
        assert data['events'] == []
        assert data['meta']['blockSize'] == 512
        assert data['meta']['defNames'] == []
        assert data['meta']['defs'] == {}
        assert 'spatial' not in data['meta']

    def test_a_stereo_score_lists_its_defs_and_no_spatial(self, tmp_path):
        s = Score()
        uc = UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
                inst=STEREO)
        s.add(uc, name='x')
        data, _ = write(s, tmp_path)
        assert data['meta']['defNames'] == ['kl_tri']
        assert 'spatial' not in data['meta']
        assert all('speakerLane' not in e for e in news(data))


class TestSamples:
    @pytest.fixture
    def tiny_wav(self):
        """100 frames of silence, mono, 16-bit, 44.1 kHz -- every number
        in meta.samples is derivable from this constructor by hand."""
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(b'\x00\x00' * 100)
        data = buf.getvalue()
        register_sample('nsp_tiny', data)
        try:
            yield data
        finally:
            unregister_sample('nsp_tiny')

    def test_a_referenced_sample_is_written_beside_the_json(self, tmp_path,
                                                             tiny_wav):
        inst = SynthDefInstrument.sampler('nsp_tiny')
        s = Score()
        uc = UC(tempus='4/4', prolatio=(1,), beat='1/4', bpm=120)
        uc.set(uc.leaves, inst=inst)
        s.add(uc, name='x')
        data, path = write(s, tmp_path, name='piece.json')
        entry = data['meta']['samples']['nsp_tiny']
        assert entry['file'] == 'piece_samples/nsp_tiny.wav'
        assert entry['channels'] == 1
        assert entry['sampleRate'] == 44100
        assert entry['frames'] == 100
        assert entry['duration'] == pytest.approx(100 / 44100, abs=1e-6)
        assert (tmp_path / 'piece_samples' / 'nsp_tiny.wav').read_bytes() \
            == tiny_wav
        (ev,) = news(data)
        assert ev['pfields']['buf'] == 'nsp_tiny'
        assert data['meta']['defNames'] == ['kl_sampler1']
