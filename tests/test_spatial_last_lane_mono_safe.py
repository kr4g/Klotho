"""The last speaker for a 2-out def: allowed only for a def MARKED mono-safe.

Docket NSP-3: ``_refuse_lane_overrun`` refused ``lane + outs > width``, so
on a 24-speaker array speaker 24 was unreachable for every 2-out def even
under the point-source rule (pan pinned to -1), because nothing in the
registry could prove the def's second channel is exactly silent at pan -1.

The relaxation (2026-10-01, Sonic Pavilion item C2).  A bank's loader may
MARK a runtime-registered def ``mono_safe`` after an NRT render has shown
its second channel bit-exact 0.0 at ``pan=-1`` (the canary check NSP-3
names).  The mark is a claim about compiled bytes, so:

* only a runtime-registered def can carry it (bundled defs are not
  markable: nothing rendered them);
* it is refused for a def that does not write exactly 2 channels, that
  declares no ``pan`` control (nothing pins it), or whose output stage is
  not additive (``XOut``/``ReplaceOut`` would overwrite the lane above the
  last speaker; ``Out``/``OffsetOut`` add exactly 0.0 to it, which is a
  no-op).

With the mark, a 2-out def may sit on the LAST lane when its pan is pinned
or authored to -1 -- and only then.  An authored pan other than -1 at the
last speaker (on the ``new`` or on a later ``set``) is refused, because
that voice really would sound on a lane that does not exist.  Everywhere
else the mark changes nothing.  The refusal always says WHY: no pan
control, not marked, or the authored pan.

Hand-derived expectations: the PAVILION grid is 6 x 4, column-major
labels 1..24, so speaker 24 is lane 23, speaker 23 is lane 22, speaker 1
is lane 0; speaker 25 does not exist.  ``kl_tri`` (bundled) is 0 in / 2
out with a ``pan`` control per ``assets/io.json`` and ``manifest.json``.
The runtime probes below register kl_tri's compiled bytes under new names
so that the mark can be exercised without a new fixture; the hand records
follow the pattern ``test_spatial_point_source_rule`` uses for its
no-pan probe.
"""

import json
import warnings
from pathlib import Path

import pytest

import klotho
from klotho.thetos import CompositionalUnit as UC
from klotho.thetos import SpeakerArray
from klotho.thetos.composition.events import Event
from klotho.thetos.composition.score import Score
from klotho.thetos.instruments._shared import ss_synth_controls
from klotho.topos.collections.sequences import Pattern
from klotho.utils.playback.supersonic import converters, registry
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_animation_events,
    convert_score_to_sc_events,
)

_PROBE_DIR = Path(__file__).parent / 'fixtures' / 'synthdefs'
_KL_TRI = (Path(klotho.__file__).parent / 'utils' / 'playback' / 'supersonic'
           / 'assets' / 'synthdefs' / 'instruments' / 'kl_tri.scsyndef')

MONO = 'spatial_probe_mono'       # outs == 1
STEREO = 'kl_tri'                 # bundled 2-out with pan; never markable
SAFE = 'nsp_probe_marked'         # kl_tri's bytes at runtime, MARKED mono-safe
UNMARKED = 'nsp_probe_unmarked'   # the same bytes, registered, not marked
NOPAN = 'nsp_probe_nopan'         # hand record: 2 out, no pan control
XOUT = 'nsp_probe_xout'           # hand record: 2 out, pan, XOut writer
XOUT_FIXTURE = 'io_probe_xout2'   # real XOut probe: 2 out, no pan


def _hand_record(controls, writer):
    return {
        'b64': '', 'controls': dict(controls), 'kind': 'inst',
        'io': {'ins': 0, 'outs': 2, 'reads': [],
               'writes': [{'ugen': writer, 'rate': 'audio', 'channels': 2}]},
    }


@pytest.fixture(autouse=True)
def _probe_defs():
    registry.register_compiled_file(_PROBE_DIR / f'{MONO}.scsyndef',
                                    kind='inst')
    registry.register_compiled_file(_PROBE_DIR / f'{XOUT_FIXTURE}.scsyndef',
                                    kind='fx')
    tri_bytes = _KL_TRI.read_bytes()
    tri_controls = ss_synth_controls(STEREO)
    assert 'pan' in tri_controls
    registry.register_compiled(SAFE, tri_bytes, tri_controls, kind='inst')
    registry.register_compiled(UNMARKED, tri_bytes, tri_controls, kind='inst')
    registry._RUNTIME[NOPAN] = _hand_record({'freq': 440.0, 'amp': 0.1}, 'Out')
    registry._RUNTIME[XOUT] = _hand_record(
        {'freq': 440.0, 'amp': 0.1, 'pan': 0.0}, 'XOut')
    registry._REGISTRY_VERSION += 1
    registry.mark_mono_safe([SAFE])
    getattr(converters, '_PAN_WARNED_DEFS', set()).clear()
    try:
        yield
    finally:
        registry.clear_runtime()
        getattr(converters, '_PAN_WARNED_DEFS', set()).clear()


def pavilion():
    return SpeakerArray.grid(cols=6, rows=4, col_spacing=50.0,
                             row_spacing=60.0, name='PAVILION')


def unit(inst, speakers, pan=None):
    uc = UC(tempus='4/4', prolatio=(1,) * len(speakers), beat='1/4', bpm=120,
            inst=inst)
    uc.set(uc.leaves, speaker=Pattern(list(speakers)))
    if pan is not None:
        uc.set_pfields(uc.leaves, pan=pan)
    return uc


def score(inst, speakers, pan=None, track='array'):
    s = Score().track(track, speakers=pavilion())
    s.add(unit(inst, speakers, pan), name='x',
          **({} if track == 'main' else {'track': track}))
    return s


def news(payload):
    return [e for e in payload['events'] if e['type'] == 'new']


def sets(payload):
    return [e for e in payload['events'] if e['type'] == 'set']


def rows(payload):
    return [(e['speaker'], e['speakerLane'], e['pfields'].get('pan', 'absent'))
            for e in news(payload)]


# ---------------------------------------------------------------------------
# 1. Speaker 24 with a marked def: lane 23, pan -1, on every entry point
# ---------------------------------------------------------------------------


class TestTheLastSpeaker:
    def test_a_marked_def_at_speaker_24_writes_lane_23_pinned(self):
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            payload = convert_score_to_sc_events(score(SAFE, (24,)))
        assert rows(payload) == [(24, 23, -1.0)]

    def test_play_plot_and_write_agree(self, tmp_path):
        """One rule, three entry points: the file must not refuse what the
        audition played, nor the other way round."""
        plain = rows(convert_score_to_sc_events(score(SAFE, (24, 1, 24))))
        animated = rows(convert_score_to_sc_animation_events(
            score(SAFE, (24, 1, 24))))
        out = tmp_path / 'last.json'
        score(SAFE, (24, 1, 24)).write(str(out))
        data = json.loads(out.read_text())
        written = [(e['speaker'], e['speakerLane'], e['pfields']['pan'])
                   for e in data['events'] if e['type'] == 'new']
        assert plain == animated == written == \
            [(24, 23, -1.0), (1, 0, -1.0), (24, 23, -1.0)]

    def test_on_the_main_chain_too(self):
        payload = convert_score_to_sc_events(score(SAFE, (24,), track='main'))
        assert rows(payload) == [(24, 23, -1.0)]
        assert news(payload)[0]['group'] == 'default'

    def test_a_loose_event_at_speaker_24(self):
        s = Score().track('array', speakers=pavilion())
        s.add(Event(inst=SAFE, dur=1.0, pfields={'freq': 440.0},
                    mfields={'speaker': 24}),
              name='e', track='array')
        assert rows(convert_score_to_sc_events(s)) == [(24, 23, -1.0)]

    def test_everywhere_else_the_mark_changes_nothing(self):
        """Lanes 0 and 22 for speakers 1 and 23, pinned -1 -- exactly what
        an unmarked def gets.  The two payloads differ only by defName."""
        marked = convert_score_to_sc_events(score(SAFE, (1, 23)))
        unmarked = convert_score_to_sc_events(score(UNMARKED, (1, 23)))
        assert rows(marked) == rows(unmarked) == [(1, 0, -1.0), (23, 22, -1.0)]
        strip = lambda p: [{k: v for k, v in e.items()
                            if k not in ('defName', 'id', '_logicalStepId',
                                         '_polyGroupId')}
                           for e in news(p)]
        assert strip(marked) == strip(unmarked)


# ---------------------------------------------------------------------------
# 2. Still refused -- and told why
# ---------------------------------------------------------------------------


class TestStillRefused:
    def test_an_unmarked_def_at_speaker_24_is_refused_and_told_to_mark(self):
        with pytest.raises(ValueError) as e:
            convert_score_to_sc_events(score(UNMARKED, (24,)))
        msg = str(e.value)
        assert 'writes 2 channels' in msg
        assert 'the array ends at 24' in msg
        assert 'not marked mono-safe' in msg
        assert 'mark_mono_safe' in msg
        assert repr(UNMARKED) in msg
        assert '1-channel SynthDef' in msg

    def test_a_bundled_def_is_refused_the_same_way(self):
        with pytest.raises(ValueError, match='not marked mono-safe'):
            convert_score_to_sc_events(score(STEREO, (24,)))

    def test_a_two_out_def_with_no_pan_control_is_refused_with_that_reason(self):
        with pytest.raises(ValueError) as e:
            convert_score_to_sc_events(score(NOPAN, (24,)))
        msg = str(e.value)
        assert 'no pan control' in msg
        assert 'mark_mono_safe' not in msg   # marking would not help

    def test_the_file_is_refused_too_and_nothing_is_written(self, tmp_path):
        out = tmp_path / 'refused.json'
        with pytest.raises(ValueError, match='not marked mono-safe'):
            score(UNMARKED, (24,)).write(str(out))
        assert not out.exists()

    @pytest.mark.parametrize('inst', [SAFE, MONO, STEREO, UNMARKED])
    def test_speaker_25_is_refused_for_everything(self, inst):
        """There is no speaker 25: a label the array does not carry is
        refused before width is ever considered, marked or not."""
        with pytest.raises(ValueError) as e:
            convert_score_to_sc_events(score(inst, (25,)))
        msg = str(e.value)
        assert 'no speaker labelled 25' in msg
        assert 'mono-safe' not in msg

    def test_a_marked_def_at_speaker_23_and_24_in_one_unit(self):
        """Mixed: 23 is an ordinary lane, 24 the relaxed one; both pass."""
        assert rows(convert_score_to_sc_events(score(SAFE, (23, 24)))) == \
            [(23, 22, -1.0), (24, 23, -1.0)]


# ---------------------------------------------------------------------------
# 3. Authored pan at the last speaker: only -1 is a point source
# ---------------------------------------------------------------------------


class TestAuthoredPanAtTheLastSpeaker:
    def test_an_authored_minus_one_is_allowed_and_does_not_warn(self):
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            payload = convert_score_to_sc_events(score(SAFE, (24,), pan=-1))
        assert rows(payload) == [(24, 23, -1.0)]

    def test_an_authored_pan_other_than_minus_one_is_refused(self):
        with pytest.raises(ValueError) as e:
            convert_score_to_sc_events(score(SAFE, (24,), pan=0.3))
        msg = str(e.value)
        assert 'sets pan=0.3' in msg
        assert 'pan=-1' in msg

    def test_an_authored_zero_is_refused_too(self):
        """0.0 is the compiled default and would be pinned if unauthored;
        authored, it means centre, which needs a lane that is not there."""
        with pytest.raises(ValueError, match='sets pan=0.0'):
            convert_score_to_sc_events(score(SAFE, (24,), pan=0.0))

    def test_a_scheduled_set_of_pan_on_the_last_lane_is_refused(self):
        s = Score().track('array', speakers=pavilion())
        item = s.add(Event(inst=SAFE, dur=2.0, pfields={'freq': 440.0},
                           mfields={'speaker': 24}),
                     name='e', track='array')
        s.set(item, at=0.5, pan=0.3)
        with pytest.raises(ValueError) as e:
            convert_score_to_sc_events(s)
        msg = str(e.value)
        assert 'pan=0.3' in msg and repr(24) in msg

    def test_a_scheduled_set_of_minus_one_on_the_last_lane_is_fine(self):
        s = Score().track('array', speakers=pavilion())
        item = s.add(Event(inst=SAFE, dur=2.0, pfields={'freq': 440.0},
                           mfields={'speaker': 24}),
                     name='e', track='array')
        s.set(item, at=0.5, pan=-1)
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            payload = convert_score_to_sc_events(s)
        (ev,) = news(payload)
        (st,) = sets(payload)
        assert (ev['speakerLane'], ev['pfields']['pan']) == (23, -1.0)
        assert (st['speakerLane'], st['pfields']['pan']) == (23, -1.0)

    def test_an_unauthored_continuation_at_the_last_lane_is_pinned(self):
        """A slur by Instrument object carries the instrument's pan 0.0 on
        the continuation; unauthored, it is pinned, not refused."""
        from klotho.thetos.instruments.synthdef import SynthDefInstrument
        s = Score().track('array', speakers=pavilion())
        uc = UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
                inst=SynthDefInstrument.from_manifest(SAFE))
        uc.set(uc.leaves, speaker=24)
        uc.apply_slur(node=uc._rt.root)
        s.add(uc, name='x', track='array')
        payload = convert_score_to_sc_events(s)
        (head,) = news(payload)
        (cont,) = sets(payload)
        assert (head['speakerLane'], head['pfields']['pan']) == (23, -1.0)
        assert (cont['speakerLane'], cont['pfields']['pan']) == (23, -1.0)


class TestAnAuthoredMinusOneAnywhere:
    def test_an_authored_minus_one_does_not_warn(self):
        """The warning says the voice 'also sounds from the next lane up'.
        At pan -1 it does not, so the warning would be false: an authored
        -1 is the composer asking for a point source and is kept quietly.
        (Marked or not -- this is about the value, not the mark.)"""
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            payload = convert_score_to_sc_events(score(UNMARKED, (1, 2), pan=-1))
        assert rows(payload) == [(1, 0, -1.0), (2, 1, -1.0)]

    def test_any_other_authored_value_still_warns_once(self):
        with pytest.warns(UserWarning, match=UNMARKED) as record:
            convert_score_to_sc_events(score(UNMARKED, (1, 2), pan=0.5))
        assert len([w for w in record if UNMARKED in str(w.message)]) == 1


# ---------------------------------------------------------------------------
# 4. The mark itself
# ---------------------------------------------------------------------------


class TestMarkMonoSafe:
    def test_marks_and_reports(self):
        assert registry.is_mono_safe(SAFE) is True
        assert registry.is_mono_safe(UNMARKED) is False
        assert registry.is_mono_safe(STEREO) is False
        assert registry.runtime_mono_safe() == frozenset({SAFE})

    def test_marking_returns_the_names_and_is_idempotent(self):
        assert registry.mark_mono_safe([SAFE, UNMARKED]) == [SAFE, UNMARKED]
        assert registry.runtime_mono_safe() == frozenset({SAFE, UNMARKED})
        assert registry.mark_mono_safe([SAFE]) == [SAFE]

    def test_refuses_a_name_not_registered_at_runtime(self):
        """kl_tri is bundled, so it is in the manifest -- and still not
        markable: the mark is a claim about bytes somebody rendered."""
        with pytest.raises(ValueError) as e:
            registry.mark_mono_safe([STEREO])
        msg = str(e.value)
        assert repr(STEREO) in msg and 'not registered at runtime' in msg
        assert registry.is_mono_safe(STEREO) is False

    def test_refuses_an_unknown_name(self):
        with pytest.raises(ValueError, match='no_such_def'):
            registry.mark_mono_safe(['no_such_def'])

    def test_refuses_a_def_without_pan(self):
        with pytest.raises(ValueError, match='no pan control'):
            registry.mark_mono_safe([NOPAN])
        assert registry.is_mono_safe(NOPAN) is False

    def test_refuses_a_one_out_def(self):
        with pytest.raises(ValueError, match='writes 1 channel'):
            registry.mark_mono_safe([MONO])

    def test_refuses_a_non_additive_writer(self):
        with pytest.raises(ValueError, match='XOut'):
            registry.mark_mono_safe([XOUT])
        assert registry.is_mono_safe(XOUT) is False

    def test_names_every_reason_at_once(self):
        """The real XOut probe has no pan AND a non-additive writer."""
        with pytest.raises(ValueError) as e:
            registry.mark_mono_safe([XOUT_FIXTURE])
        msg = str(e.value)
        assert 'no pan control' in msg and 'XOut' in msg

    def test_all_or_nothing(self):
        with pytest.raises(ValueError):
            registry.mark_mono_safe([UNMARKED, NOPAN])
        assert registry.is_mono_safe(UNMARKED) is False

    def test_register_compiled_can_mark_at_registration(self):
        name = 'nsp_probe_marked_at_birth'
        registry.register_compiled(name, _KL_TRI.read_bytes(),
                                   ss_synth_controls(STEREO), kind='inst',
                                   mono_safe=True)
        assert registry.is_mono_safe(name) is True
        assert rows(convert_score_to_sc_events(score(name, (24,)))) == \
            [(24, 23, -1.0)]

    def test_register_compiled_refuses_an_invalid_mark_and_registers_nothing(self):
        name = 'nsp_probe_mono_marked'
        with pytest.raises(ValueError, match='writes 1 channel'):
            registry.register_compiled(
                name, (_PROBE_DIR / f'{MONO}.scsyndef').read_bytes(),
                {'out': 0.0, 'freq': 440.0, 'amp': 0.1, 'duration': 1.0},
                kind='inst', mono_safe=True)
        assert not registry.is_registered(name)

    def test_clear_runtime_drops_the_mark(self):
        registry.clear_runtime()
        assert registry.is_mono_safe(SAFE) is False
        assert registry.runtime_mono_safe() == frozenset()


# ---------------------------------------------------------------------------
# 5. The file says which defs carry the mark
# ---------------------------------------------------------------------------


class TestTheFile:
    def test_meta_defs_carries_mono_safe(self, tmp_path):
        s = Score().track('array', speakers=pavilion())
        s.add(unit(SAFE, (24,)), name='a', track='array')
        s.add(unit(MONO, (1,)), name='b', track='array', at=0.0)
        s.add(unit(STEREO, (2,)), name='c', track='array', at=0.0)
        out = tmp_path / 'marked.json'
        s.write(str(out))
        defs = json.loads(out.read_text())['meta']['defs']
        assert {k: v['monoSafe'] for k, v in defs.items()} == {
            SAFE: True, MONO: False, STEREO: False}
        assert defs[SAFE] == {'kind': 'inst', 'gate': True, 'ins': 0,
                              'outs': 2, 'monoSafe': True}
