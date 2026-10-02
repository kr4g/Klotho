"""The point-source rule: a 2-channel def on a speaker lane is pinned to it.

Every bundled instrument, and every ``sp_*`` def in the Sonic Pavilion bank,
writes two channels.  On a 24-speaker array a 2-out def at speaker ``k``
therefore also sounds on speaker ``k+1`` whenever its ``pan`` is anything
but -1 -- and the compiled default is 0.0, dead centre, so the bleed is the
DEFAULT, not something a composer has to ask for.

The rule (ruled 2026-10-01 for the Sonic Pavilion native-player contract):

    On a spatial track, a ``new`` event for a def that writes 2 channels
    AND declares a ``pan`` control gets ``pan = -1.0`` when the composer did
    not set pan on that event.  When the composer DID set it, the value is
    kept and Klotho warns once per def, because the voice will also sound
    on the next speaker.

"Did not set" is PROVENANCE, not a value: the compiled default 0.0 and an
authored 0.0 are the same number in the payload (see the AUD-49 note on
``_timelinePfields`` for the same problem one field over).  Lowering is the
only layer that knows, so it records which pfields the composer authored in
a side table that never enters the payload -- a non-spatial score's payload
is byte-identical to what it was.

The rule lives in ``_apply_spatial_routing`` -- the one pass that knows the
track's array AND the def's width -- so ``play(score)``, ``plot(score)`` and
``Score.write`` all see it: there is exactly one place for it to be.
"""

import json
import warnings
from pathlib import Path

import pytest

from klotho.thetos import CompositionalUnit as UC
from klotho.thetos import SpeakerArray
from klotho.thetos.composition.events import Event
from klotho.thetos.composition.score import Score
from klotho.topos.collections.sequences import Pattern
from klotho.utils.playback.supersonic import registry
from klotho.utils.playback.supersonic import converters
from klotho.utils.playback.supersonic.converters import (
    convert_score_to_sc_animation_events,
    convert_score_to_sc_events,
)

_PROBE_DIR = Path(__file__).parent / 'fixtures' / 'synthdefs'

MONO = 'spatial_probe_mono'     # outs == 1 -- has no pan control at all
STEREO = 'kl_tri'               # outs == 2, declares pan (default 0.0)
STEREO_2 = 'kl_saw'             # a second 2-out def with pan
NOPAN = 'nsp_probe_nopan'       # outs == 2, no pan control (hand-registered)


@pytest.fixture(autouse=True)
def _probe_defs():
    registry.register_compiled_file(_PROBE_DIR / f'{MONO}.scsyndef',
                                    kind='inst')
    # A 2-out instrument WITHOUT a pan control.  Nothing bundled is one
    # (every bundled 2-out instrument declares pan), so it is registered by
    # hand, the way test_spatial_lowering registers 'ghost_inst'.
    registry._RUNTIME[NOPAN] = {
        'b64': '', 'controls': {'freq': 440.0, 'amp': 0.1}, 'kind': 'inst',
        'io': {'ins': 0, 'outs': 2, 'reads': [], 'writes': ['out']},
    }
    registry._REGISTRY_VERSION += 1
    # The warning is once per def PER PROCESS, so every test starts clean.
    getattr(converters, '_PAN_WARNED_DEFS', set()).clear()
    try:
        yield
    finally:
        registry.clear_runtime()
        getattr(converters, '_PAN_WARNED_DEFS', set()).clear()


def quad():
    return SpeakerArray.grid(cols=2, rows=2, col_spacing=50.0,
                             row_spacing=60.0, name='QUAD')


def unit(inst, speakers, n=None):
    n = len(speakers) if n is None else n
    uc = UC(tempus='4/4', prolatio=(1,) * n, beat='1/4', bpm=120, inst=inst)
    uc.set(uc.leaves, speaker=Pattern(list(speakers)))
    return uc


def news(payload):
    return [e for e in payload['events'] if e['type'] == 'new']


def sets(payload):
    return [e for e in payload['events'] if e['type'] == 'set']


def spatial_score(inst=STEREO, speakers=(1, 2, 1, 2)):
    s = Score().track('array', speakers=quad())
    s.add(unit(inst, speakers), name='x', track='array')
    return s


# ---------------------------------------------------------------------------
# 1. The pin: an unauthored pan on a 2-out def becomes -1 on a spatial lane
# ---------------------------------------------------------------------------


class TestThePin:
    def test_unauthored_pan_is_pinned_to_minus_one(self):
        """Speaker 1 on a 2x2 grid is lane 0; a 2-out def would otherwise
        occupy lanes 0 and 1 at pan 0.0 (the compiled default).  Pinned,
        it occupies lane 0 alone."""
        payload = convert_score_to_sc_events(spatial_score())
        assert [(e['speakerLane'], e['pfields']['pan']) for e in news(payload)] \
            == [(0, -1.0), (1, -1.0), (0, -1.0), (1, -1.0)]

    def test_the_payload_proves_lane_k_plus_one_is_silent(self):
        """What the native player reads: speakerLane is the ONE lane the
        synth is written to, and pan == -1 is what keeps the second
        channel of Pan2 at exactly zero.  Both together are the proof
        that a 2-out def at speaker 1 no longer emits on speaker 2."""
        payload = convert_score_to_sc_events(spatial_score(speakers=(1,)))
        (ev,) = news(payload)
        assert ev['defName'] == STEREO
        assert ev['speaker'] == 1
        assert ev['speakerLane'] == 0
        assert ev['pfields']['pan'] == -1.0

    def test_play_plot_and_write_agree(self, tmp_path):
        """One rule, three entry points.  plot(score) lowers through its
        own walk, and Score.write serializes the play payload; a rule
        that reached only one of them would make the file sound
        different from the audition."""
        plain = [e['pfields']['pan'] for e in news(
            convert_score_to_sc_events(spatial_score()))]
        animated = [e['pfields']['pan'] for e in news(
            convert_score_to_sc_animation_events(spatial_score()))]
        out = tmp_path / 'pinned.json'
        spatial_score().write(str(out))
        written = [e['pfields']['pan'] for e in
                   json.loads(out.read_text())['events']
                   if e['type'] == 'new']
        assert plain == animated == written == [-1.0] * 4

    def test_a_non_spatial_track_is_untouched(self):
        """No lane, no pin: a stereo track's payload is byte-identical to
        what it was.  Two shapes, because they differ in the baseline: a
        STRING instrument carries no pan key at all (scsynth uses the
        compiled default), and an Instrument object carries its pfield
        defaults, pan 0.0 among them.  Neither may change."""
        from klotho.thetos.instruments.synthdef import SynthDefInstrument
        s = Score().track('dry')
        by_name = UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
                     inst=STEREO)
        by_object = UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
                       inst=SynthDefInstrument.from_manifest(STEREO))
        s.add(by_name, name='by_name', track='dry')
        s.add(by_object, name='by_object', track='dry', at=0.0)
        payload = convert_score_to_sc_events(s)
        pans = [e['pfields'].get('pan', 'absent') for e in news(payload)]
        assert len(pans) == 4
        assert pans.count(0.0) == 2 and pans.count('absent') == 2
        assert all('speakerLane' not in e for e in news(payload))

    def test_a_string_instrument_gains_the_pin(self):
        """A string ``inst`` carries NO pan key (its defaults are never
        merged), so scsynth would play the compiled centre.  The pin has
        to add the key, not just overwrite one."""
        payload = convert_score_to_sc_events(spatial_score(speakers=(1,)))
        (ev,) = news(payload)
        assert ev['pfields']['pan'] == -1.0

    def test_a_one_channel_def_gains_no_pan_key(self):
        """A point source has no pan to pin.  The existing refusal of an
        AUTHORED pan on a 1-out def stands beside this (see
        test_spatial_lowering); here the rule must not invent the key."""
        payload = convert_score_to_sc_events(
            spatial_score(inst=MONO, speakers=(1, 2, 3, 4)))
        assert all('pan' not in e['pfields'] for e in news(payload))

    def test_a_two_channel_def_without_a_pan_control_is_left_alone(self):
        """Nothing to pin: the def has no pan control, so it really does
        occupy two adjacent speakers, which is the documented contract
        for a 2-out def.  No key is invented and nothing warns."""
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            payload = convert_score_to_sc_events(
                spatial_score(inst=NOPAN, speakers=(1, 3)))
        assert [e['speakerLane'] for e in news(payload)] == [0, 2]
        assert all('pan' not in e['pfields'] for e in news(payload))


# ---------------------------------------------------------------------------
# 2. Provenance: an authored pan is kept, and warned about once per def
# ---------------------------------------------------------------------------


class TestAuthoredPan:
    def test_authored_pan_is_kept_and_warned_once_per_def(self):
        s = Score().track('array', speakers=quad())
        uc = unit(STEREO, (1, 2, 1, 2))
        uc.set_pfields(uc.leaves, pan=0.5)
        s.add(uc, name='x', track='array')
        with pytest.warns(UserWarning, match=STEREO) as record:
            payload = convert_score_to_sc_events(s)
        assert [e['pfields']['pan'] for e in news(payload)] == [0.5] * 4
        ours = [w for w in record if STEREO in str(w.message)]
        assert len(ours) == 1
        msg = str(ours[0].message)
        assert 'pan' in msg and 'point source' in msg

    def test_an_authored_zero_is_authored(self):
        """0.0 is the compiled default.  An authored 0.0 is the same
        number and a different fact: the composer asked for centre, so
        it is kept and warned about, not pinned."""
        s = Score().track('array', speakers=quad())
        uc = unit(STEREO, (1, 2))
        uc.set_pfields(uc.leaves, pan=0.0)
        s.add(uc, name='x', track='array')
        with pytest.warns(UserWarning, match=STEREO):
            payload = convert_score_to_sc_events(s)
        assert [e['pfields']['pan'] for e in news(payload)] == [0.0, 0.0]

    def test_the_warning_is_once_per_def_across_conversions(self):
        s = Score().track('array', speakers=quad())
        uc = unit(STEREO, (1, 2))
        uc.set_pfields(uc.leaves, pan=0.5)
        s.add(uc, name='x', track='array')
        with pytest.warns(UserWarning, match=STEREO):
            convert_score_to_sc_events(s)
        with warnings.catch_warnings(record=True) as again:
            warnings.simplefilter('always')
            convert_score_to_sc_events(s)
        assert [w for w in again if STEREO in str(w.message)] == []

    def test_a_second_def_warns_on_its_own(self):
        s = Score().track('array', speakers=quad())
        a = unit(STEREO, (1, 2))
        a.set_pfields(a.leaves, pan=0.5)
        b = unit(STEREO_2, (1, 2))
        b.set_pfields(b.leaves, pan=0.5)
        s.add(a, name='a', track='array')
        s.add(b, name='b', track='array', at=0.0)
        with warnings.catch_warnings(record=True) as record:
            warnings.simplefilter('always')
            convert_score_to_sc_events(s)
        defs = sorted(
            d for d in (STEREO, STEREO_2)
            if any(d in str(w.message) for w in record))
        assert defs == sorted([STEREO, STEREO_2])

    def test_an_instrument_default_is_not_authored(self):
        """A pan carried by the INSTRUMENT (its pfield defaults) is not a
        pan set on the event: the rule is about what the composer wrote
        on the note, and pins it like the compiled default."""
        from klotho.thetos.instruments.synthdef import SynthDefInstrument
        inst = SynthDefInstrument.from_manifest(STEREO, name='centred',
                                                pan=0.0)
        payload = convert_score_to_sc_events(
            spatial_score(inst=inst, speakers=(1, 2)))
        assert [e['pfields']['pan'] for e in news(payload)] == [-1.0, -1.0]


# ---------------------------------------------------------------------------
# 3. Held notes: a continuation `set` must not re-pan the node mid-note
# ---------------------------------------------------------------------------


class TestHeldNotes:
    def _slurred(self, pan_on_second=None, by_object=True):
        from klotho.thetos.instruments.synthdef import SynthDefInstrument
        inst = SynthDefInstrument.from_manifest(STEREO) if by_object else STEREO
        s = Score().track('array', speakers=quad())
        uc = UC(tempus='4/4', prolatio=(1, 1), beat='1/4', bpm=120,
                inst=inst)
        uc.set(uc.leaves, speaker=1)
        if pan_on_second is not None:
            uc.set_pfields(uc.leaves[1], pan=pan_on_second)
        uc.apply_slur(node=uc._rt.root)
        s.add(uc, name='x', track='array')
        return s

    def test_an_unauthored_continuation_is_pinned_too(self):
        """A slur lowers to ONE synth plus a `set` per continuation, and
        with an Instrument object the continuation carries the full
        pfield dict -- the instrument's pan 0.0 included.  Left alone,
        that `set` would swing the node back to centre half-way through
        the note."""
        payload = convert_score_to_sc_events(self._slurred())
        (head,) = news(payload)
        (cont,) = sets(payload)
        assert head['pfields']['pan'] == -1.0
        assert cont['pfields']['pan'] == -1.0

    def test_a_continuation_that_never_mentions_pan_is_left_alone(self):
        """With a string instrument the continuation carries no pan key,
        so the node keeps the head's -1: nothing to pin, nothing added."""
        payload = convert_score_to_sc_events(self._slurred(by_object=False))
        (head,) = news(payload)
        (cont,) = sets(payload)
        assert head['pfields']['pan'] == -1.0
        assert 'pan' not in cont['pfields']

    def test_an_authored_continuation_is_kept_and_warned(self):
        """Provenance is per NODE, not per synth: the head authored
        nothing (pinned), the second leaf authored 0.25 (kept)."""
        with pytest.warns(UserWarning, match=STEREO):
            payload = convert_score_to_sc_events(self._slurred(0.25))
        (head,) = news(payload)
        (cont,) = sets(payload)
        assert head['pfields']['pan'] == -1.0
        assert cont['pfields']['pan'] == 0.25


# ---------------------------------------------------------------------------
# 4. The loose-Event path (Score.new / Score.set) is the same rule
# ---------------------------------------------------------------------------


class TestLooseEvents:
    def test_an_event_with_no_pan_is_pinned(self):
        s = Score().track('array', speakers=quad())
        s.add(Event(inst=STEREO, dur=1.0, pfields={'freq': 440.0},
                    mfields={'speaker': 2}),
              name='e', track='array')
        payload = convert_score_to_sc_events(s)
        (ev,) = news(payload)
        assert (ev['speakerLane'], ev['pfields']['pan']) == (1, -1.0)

    def test_an_authored_pan_on_the_event_is_kept(self):
        s = Score().track('array', speakers=quad())
        s.add(Event(inst=STEREO, dur=1.0,
                    pfields={'freq': 440.0, 'pan': 0.0},
                    mfields={'speaker': 2}),
              name='e', track='array')
        with pytest.warns(UserWarning, match=STEREO):
            payload = convert_score_to_sc_events(s)
        (ev,) = news(payload)
        assert ev['pfields']['pan'] == 0.0

    def test_a_scheduled_set_of_pan_is_authored(self):
        """Score.set(item, at=..., pan=...) is the composer writing pan on
        the live node: kept, and the def warned about once (the `new`
        was unauthored and is pinned)."""
        s = Score().track('array', speakers=quad())
        item = s.add(Event(inst=STEREO, dur=2.0, pfields={'freq': 440.0},
                           mfields={'speaker': 1}),
                     name='e', track='array')
        s.set(item, at=0.5, pan=0.3)
        with pytest.warns(UserWarning, match=STEREO) as record:
            payload = convert_score_to_sc_events(s)
        (ev,) = news(payload)
        (st,) = sets(payload)
        assert ev['pfields']['pan'] == -1.0
        assert st['pfields']['pan'] == 0.3
        assert len([w for w in record if STEREO in str(w.message)]) == 1
