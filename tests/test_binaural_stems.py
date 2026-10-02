"""Binaural stems: the API, the lowered meta, and the stem-tap topology.

``play(score, record=True)`` already records a spatial score's MIX through
the headphone fold (``__spatialDecodeN`` on main).  Its stems did not go
through the fold: each stem tap was a stereo ``__busRouter`` reading lanes
0-1 of the track, so a 24-speaker track's stem carried speakers 1 and 2 and
nothing else (the scheduler said so in a warning).  This feature decodes
each stem through its own ``__spatialDecodeW`` reading the SAME geometry
buffer, so:

* every stem is a stereo file of the whole track as the listener hears it;
* the stems SUM TO THE MIX (the decoder is linear and the taps read the
  post-fader bus the summing routers read) -- pinned numerically in
  ``test_binaural_stems_nrt.py``;
* a stereo track inside a spatial score decodes through ``__spatialDecode2``
  on lanes 0-1 of the array's table, which is exactly where the mix puts it.

The option rides the record path end to end: ``play(score, record=True,
binaural=True)`` pre-checks a "binaural" box the widget shows for any
score with geometry; the bridge passes ``binauralStems`` into ``play()``;
``scheduler_core.js`` hands it to ``setupStemTaps``.  Nothing changes when
the option is off -- the plain-stems transcript is A/B'd against the
committed sources.

``travel`` and ``shadow_ild_db`` are lowering options (the coefficient
table is computed in Python), reachable from ``play``, ``plot(...).play``
and ``Score.write``; the decoder entry records them.
"""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.thetos import SpeakerArray
from klotho.thetos.composition.score import Score
from klotho.topos.collections.sequences import Pattern
from klotho.utils.playback.supersonic import registry
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_animation_events,
    convert_score_to_sc_events,
)
from klotho.utils.playback.supersonic.engine import SuperSonicEngine

_ROOT = Path(__file__).parent.parent
_SS_DIR = _ROOT / "klotho" / "utils" / "playback" / "supersonic"
_PROBE = Path(__file__).parent / "fixtures" / "binaural_stems_probe.mjs"
_PROBE_DIR = Path(__file__).parent / 'fixtures' / 'synthdefs'
MONO = 'spatial_probe_mono'

requires_node = pytest.mark.skipif(shutil.which("node") is None,
                                   reason="node not available")


@pytest.fixture(autouse=True)
def _probe_defs():
    registry.register_compiled_file(_PROBE_DIR / f'{MONO}.scsyndef',
                                    kind='inst')
    try:
        yield
    finally:
        registry.clear_runtime()


def quad():
    return SpeakerArray.grid(cols=2, rows=2, col_spacing=50.0,
                             row_spacing=60.0, name='QUAD')


def unit(inst=MONO, n=4, speakers=(1, 2, 3, 4)):
    uc = UC(tempus='4/4', prolatio=(1,) * n, beat='1/4', bpm=120, inst=inst)
    if speakers is not None:
        uc.set(uc.leaves, speaker=Pattern(list(speakers)))
    return uc


def spatial_score(array=None):
    """A 4-speaker track beside a stereo track."""
    array = array or quad()
    s = Score().track('array', speakers=array).track('keys')
    s.add(unit(), name='a', track='array')
    s.add(unit(inst='kl_tri', speakers=None), name='k', track='keys')
    return s, array


def labels_only_score():
    s = Score().track('array', speakers=range(1, 5)).track('keys')
    s.add(unit(), name='a', track='array')
    s.add(unit(inst='kl_tri', speakers=None), name='k', track='keys')
    return s


def decoder_of(payload, array_id='QUAD'):
    return payload['meta']['spatial']['arrays'][array_id]['decoder']


# ---------------------------------------------------------------------------
# 1. The lowering carries travel and the cue
# ---------------------------------------------------------------------------


class TestLoweringOptions:
    def test_defaults_record_full_travel_and_no_cue(self):
        s, array = spatial_score()
        dec = decoder_of(convert_score_to_sc_events(s))
        assert dec['travel'] == 1.0
        assert dec['shadowIldDb'] == 0.0
        assert tuple(dec['coefficients']) == \
            array.binaural_coefficients().flat()

    def test_travel_delays_are_published(self):
        """Per lane, (d_centre - d_min) / c.  On the 2x2 50 x 60 ft grid
        with the listener at the centroid every speaker is equidistant, so
        all four are 0; a listener elsewhere is covered by the model's own
        tests.  The point here is the KEY and its length."""
        s, array = spatial_score()
        dec = decoder_of(convert_score_to_sc_events(s))
        assert dec['travelDelays'] == [0.0, 0.0, 0.0, 0.0]

    def test_travel_scales_the_table(self):
        s, array = spatial_score()
        dec = decoder_of(convert_score_to_sc_events(s, travel=0.03))
        assert dec['travel'] == 0.03
        assert tuple(dec['coefficients']) == \
            array.binaural_coefficients(travel=0.03).flat()

    def test_a_preset_name_is_resolved_in_the_meta(self):
        s, _ = spatial_score()
        assert decoder_of(convert_score_to_sc_events(
            s, travel='close'))['travel'] == 0.03

    def test_the_cue_is_folded_into_the_gains(self):
        s, array = spatial_score()
        dec = decoder_of(convert_score_to_sc_events(s, shadow_ild_db=-6.0))
        assert dec['shadowIldDb'] == -6.0
        assert tuple(dec['coefficients']) == \
            array.binaural_coefficients(shadow_ild_db=-6.0).flat()

    def test_the_animation_payload_takes_the_same_options(self):
        s, array = spatial_score()
        dec = decoder_of(convert_score_to_sc_animation_events(
            s, travel=0.10, shadow_ild_db=-3.0))
        assert dec['travel'] == 0.10 and dec['shadowIldDb'] == -3.0
        assert tuple(dec['coefficients']) == array.binaural_coefficients(
            travel=0.10, shadow_ild_db=-3.0).flat()

    def test_a_bad_travel_is_refused_at_lowering(self):
        s, _ = spatial_score()
        with pytest.raises(ValueError, match='travel'):
            convert_score_to_sc_events(s, travel=2.0)

    def test_non_spatial_payload_is_byte_identical(self):
        """A score with no array has no decoder; the options must not
        leave a trace anywhere in its payload."""
        s = Score().track('keys')
        s.add(unit(inst='kl_tri', speakers=None), name='k', track='keys')
        # Every lowering regenerates its event uids (16 hex chars), so the
        # two payloads are compared with those masked.
        def masked(payload):
            return re.sub(r'[0-9a-f]{16}', 'ID',
                          json.dumps(payload, sort_keys=True))
        a = masked(convert_score_to_sc_events(s))
        b = masked(convert_score_to_sc_events(s, travel=0.03,
                                              shadow_ild_db=-6.0))
        assert a == b
        assert 'travel' not in a


class TestScoreWrite:
    def test_write_carries_travel(self, tmp_path):
        s, array = spatial_score()
        path = tmp_path / 'piece.json'
        s.write(str(path), travel=0.03, shadow_ild_db=-6.0)
        dec = json.loads(path.read_text())['meta']['spatial']['arrays'][
            'QUAD']['decoder']
        assert dec['travel'] == 0.03
        assert dec['shadowIldDb'] == -6.0
        assert dec['coefficients'] == list(array.binaural_coefficients(
            travel=0.03, shadow_ild_db=-6.0).flat())
        assert dec['travelDelays'] == list(
            array.binaural_coefficients().travel_delays)

    def test_write_default_is_unchanged(self, tmp_path):
        s, array = spatial_score()
        path = tmp_path / 'piece.json'
        s.write(str(path))
        dec = json.loads(path.read_text())['meta']['spatial']['arrays'][
            'QUAD']['decoder']
        assert dec['travel'] == 1.0
        assert dec['coefficients'] == list(array.binaural_coefficients().flat())


# ---------------------------------------------------------------------------
# 2. The widget: the option, the checkbox, the defs it needs
# ---------------------------------------------------------------------------


def engine(score, **kw):
    payload = convert_score_to_sc_events(score)
    return SuperSonicEngine(payload['events'], meta=payload['meta'],
                            control_data=payload['control_data'], **kw)


class TestTheRecordOption:
    def test_binaural_needs_record(self):
        s, _ = spatial_score()
        with pytest.raises(ValueError, match='record=True'):
            engine(s, binaural=True)

    def test_binaural_needs_geometry(self):
        """A labels-only array has no positions, hence no decoder: refused
        with the fix named, never a silent plain-stems fallback."""
        with pytest.raises(ValueError, match='SpeakerArray'):
            engine(labels_only_score(), record=True, binaural=True)

    def test_binaural_needs_a_spatial_score(self):
        s = Score().track('keys')
        s.add(unit(inst='kl_tri', speakers=None), name='k', track='keys')
        with pytest.raises(ValueError, match='speakers='):
            engine(s, record=True, binaural=True)

    def test_the_checkbox_is_offered_for_any_score_with_geometry(self):
        s, _ = spatial_score()
        e = engine(s, record=True)
        html = e._generate_html()
        box = re.search(rf'<input id="{e.widget_id}_binaural"[^>]*>', html)
        assert box, 'no binaural checkbox'
        assert 'checked' not in box.group(0)
        assert 'binaural' in html

    def test_binaural_true_prechecks_the_box(self):
        s, _ = spatial_score()
        e = engine(s, record=True, binaural=True)
        html = e._generate_html()
        box = re.search(rf'<input id="{e.widget_id}_binaural"[^>]*>', html)
        assert box and 'checked' in box.group(0)

    def test_no_checkbox_without_geometry(self):
        e = engine(labels_only_score(), record=True)
        assert f'{e.widget_id}_binaural' not in e._generate_html()

    def test_no_checkbox_without_record(self):
        s, _ = spatial_score()
        e = engine(s)
        assert f'{e.widget_id}_binaural' not in e._generate_html()

    def test_recording_a_spatial_score_ships_every_stem_decoder(self):
        """One decoder per distinct track width: 4 for the array and 2 for
        the stereo track (which decodes on lanes 0-1 of the same table).
        Without record only main's decoder goes out, as before."""
        s, _ = spatial_score()
        assert {'__spatialDecode4', '__spatialDecode2'} <= \
            engine(s, record=True)._needed
        plain = engine(s)._needed
        assert '__spatialDecode4' in plain          # main's fold, as before
        assert '__spatialDecode2' not in plain

    def test_recording_a_non_spatial_score_ships_no_decoder(self):
        s = Score().track('keys')
        s.add(unit(inst='kl_tri', speakers=None), name='k', track='keys')
        assert not any(n.startswith('__spatialDecode')
                       for n in engine(s, record=True)._needed)


class TestPlayPlumbing:
    """``play`` pops ``binaural`` before the converter sees it and forwards
    ``travel`` / ``shadow_ild_db`` to the lowering."""

    def test_play_forwards_the_options(self, monkeypatch):
        import klotho.utils.playback.supersonic as ss
        seen = {}

        class Fake:
            def __init__(self, events, **kw):
                seen['engine'] = kw
                seen['meta'] = kw.get('meta')

            def display(self):
                return 'displayed'

        monkeypatch.setattr(ss, 'SuperSonicEngine', Fake)
        from klotho.utils.playback.player import play
        s, array = spatial_score()
        assert play(s, record=True, binaural=True, travel='close',
                    shadow_ild_db=-6.0) == 'displayed'
        assert seen['engine']['record'] is True
        assert seen['engine']['binaural'] is True
        dec = seen['meta']['spatial']['arrays']['QUAD']['decoder']
        assert dec['travel'] == 0.03 and dec['shadowIldDb'] == -6.0

    def test_binaural_on_a_non_score_is_refused(self):
        from klotho.tonos import Pitch
        from klotho.utils.playback.player import play
        with pytest.raises(ValueError, match='Score'):
            play(Pitch('C4'), record=True, binaural=True)

    def test_plot_kwargs_know_the_options(self):
        from klotho.semeios.visualization._dispatch._klotho_plot import (
            _PLAYBACK_KWARGS,
        )
        from klotho.semeios.visualization._dispatch.plot_score import (
            _PASSTHROUGH_KWARGS,
        )
        for name in ('binaural', 'travel', 'shadow_ild_db'):
            assert name in _PLAYBACK_KWARGS
            assert name in _PASSTHROUGH_KWARGS


# ---------------------------------------------------------------------------
# 3. The topology, proved against the OSC the scheduler sends
# ---------------------------------------------------------------------------


def _probe(scenario, src=None):
    argv = ["node", str(_PROBE), scenario]
    if src is not None:
        argv += ["--src", str(src)]
    proc = subprocess.run(argv, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert 'error' not in out, out.get('error')
    return out


@pytest.fixture(scope='module')
def committed_sources():
    """The two sources as committed at HEAD, for the A/B."""
    tmp = Path(tempfile.mkdtemp(prefix='binaural_ab_'))
    for name in ('scheduler_core.js', 'scheduler_score.js'):
        rel = f'klotho/utils/playback/supersonic/{name}'
        proc = subprocess.run(['git', 'show', f'HEAD:{rel}'],
                              capture_output=True, text=True, cwd=str(_ROOT))
        if proc.returncode != 0:
            pytest.skip('HEAD sources not reachable')
        (tmp / name).write_text(proc.stdout)
    return tmp


@requires_node
class TestStemTapTopology:
    def test_plain_stems_are_routers_as_before(self):
        out = _probe('plain')
        assert [t['def'] for t in out['taps']] == ['__busRouter', '__busRouter']
        assert any('speakers 1 and 2 only' in w for w in out['warnings'])
        assert all('decoded' not in e or not e['decoded'] for e in out['layout'])

    def test_binaural_stems_decode_each_track_from_the_one_table(self):
        """array (4 wide): __spatialDecode4; keys (stereo): __spatialDecode2.
        Both read the geometry buffer main's fold reads, sit addAfter their
        track's summing router (so the post-fader bus is settled), read the
        track's fxBus and write the stem pair at 2 + 2i."""
        out = _probe('binaural')
        taps = out['taps']
        assert [t['def'] for t in taps] == ['__spatialDecode4', '__spatialDecode2']
        geom = out['geometryBufnum']
        assert geom is not None
        for t, name, out_ch in zip(taps, ('array', 'keys'), (2, 4)):
            assert t['after'] == out['routers'][name]
            assert t['inBus'] == out['fxBuses'][name]
            assert t['outBus'] == out_ch
            assert t['bufnum'] == geom
            assert t['gain'] == 1.0
        assert [e['name'] for e in out['layout']] == ['array', 'keys']
        assert [e['ch'] for e in out['layout']] == [[2, 3], [4, 5]]
        assert all(e['decoded'] is True for e in out['layout'])
        assert not any('speakers 1 and 2 only' in w for w in out['warnings'])

    def test_no_geometry_falls_back_to_routers_and_says_so(self):
        out = _probe('no_geometry')
        assert [t['def'] for t in out['taps']] == ['__busRouter', '__busRouter']
        assert out['geometryBufnum'] is None
        assert any('geometry' in w and 'binaural' in w for w in out['warnings'])

    def test_the_core_passes_the_option_through_play(self):
        out = _probe('core_play')
        assert [t['def'] for t in out['taps']] == ['__spatialDecode4', '__spatialDecode2']
        assert all(e['decoded'] is True for e in out['layout'])

    def test_plain_transcript_matches_the_committed_sources(self, committed_sources):
        """The whole tap transcript, message for message, against the
        sources before this change: the default path did not move."""
        new = _probe('plain')
        old = _probe('plain', src=committed_sources)
        assert new['tapLog'] == old['tapLog']
        assert [ {k: v for k, v in e.items() if k != 'decoded'}
                 for e in new['layout'] ] == old['layout']


# ---------------------------------------------------------------------------
# 4. Source contracts for the two files the probe cannot drive
# ---------------------------------------------------------------------------


class TestBridgeAndWidgetContract:
    BRIDGE = (_ROOT / "klotho" / "utils" / "playback" / "_animation_bridge.js").read_text()
    WIDGET = (_SS_DIR / "_engine_widget.js").read_text()
    CORE = (_SS_DIR / "scheduler_core.js").read_text()

    def test_bridge_forwards_binaural_to_play(self):
        assert re.search(r"binauralStems:\s*wantBinaural", self.BRIDGE)
        assert "options.binaural" in self.BRIDGE

    def test_widget_reads_the_checkbox(self):
        assert 'wid + "_binaural"' in self.WIDGET
        assert re.search(r"binaural:\s*!!\(binauralBox && binauralBox\.checked\)",
                         self.WIDGET)

    def test_core_hands_the_option_to_the_taps(self):
        assert re.search(r"setupStemTaps\(\{\s*binaural:\s*!!options\.binauralStems\s*\}\)",
                         self.CORE)
