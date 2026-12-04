"""F12 / AUD-167 (docket row: a negative strum became a block chord on the
Chord/Collection and animation paths).

A strum value is signed. On the Event door (a ``CompositionalUnit`` leaf with a
tuple pfield) ``strum=-0.5`` rolls the voices in REVERSE order -- the last voice
first, so an ascending chord rolls downward -- with onsets ``|strum| * D / N``
apart and every voice ending together at ``D``. The kwarg doors (``play(chord,
strum=...)``, a pitch collection played as a chord, a ``Spectrum``, a
``ChordSequence``, and the shape animation payload) clamped strum to ``[0, 1]``,
so the same negative value played a block chord there, without a diagnostic.

Every expected value below is a hand calculation from that rule, never a value
read back from the code under test:

    order_index(i) = i                 if strum >= 0
                   = N - 1 - i         if strum <  0
    onset(i)       = |strum| * D * order_index(i) / N
    dur(i)         = D - onset(i)

For N = 3, D = 2.0:
    strum = -0.5 -> onsets (voice 0, 1, 2) = (2/3, 1/3, 0)
    strum = -1   -> onsets (voice 0, 1, 2) = (4/3, 2/3, 0)
"""
from fractions import Fraction

import numpy as np
import pytest

from klotho.tonos import Pitch
from klotho.tonos.chords.chord import Chord, ChordSequence
from klotho.tonos.pitch.pitch_collections import PitchCollection
from klotho.tonos.systems.harmonic_trees import Spectrum
from klotho.thetos import CompositionalUnit
from klotho.utils.playback.animation_events import build_shape_payload
from klotho.utils.playback.supersonic.converters import convert_to_sc_events


D = 2.0

# Hand-derived per-voice onsets for N = 3, D = 2.0 (voice 0 is the lowest).
DOWN_HALF = (2.0 / 3.0, 1.0 / 3.0, 0.0)        # strum = -0.5
DOWN_FULL = (4.0 / 3.0, 2.0 / 3.0, 0.0)        # strum = -1
UP_HALF = (0.0, 1.0 / 3.0, 2.0 / 3.0)          # strum = +0.5
UP_FULL = (0.0, 2.0 / 3.0, 4.0 / 3.0)          # strum = +1


def _chord():
    # 1/1, 5/4, 3/2 on C4: three ascending voices.
    return Chord(["1/1", "5/4", "3/2"])


def _sounding(events):
    return [e for e in events
            if e.get("type") == "new" and e.get("defName") != "__rest__"]


def _onsets_by_voice(events):
    """(onset, dur) per voice, voices ordered by ascending frequency."""
    evs = sorted(_sounding(events), key=lambda e: e["pfields"]["freq"])
    return [(e["start"], e["dur"]) for e in evs]


# The animation plan rounds onsets to 6 decimals for the payload
# (animation_events._plan_from_shape), so that door is compared at 1e-6.
ANIM_TOL = 1e-6


def _assert_onsets(events, expected_onsets, total=D, tol=1e-9):
    got = _onsets_by_voice(events)
    assert len(got) == len(expected_onsets), got
    for (start, dur), want in zip(got, expected_onsets):
        assert start == pytest.approx(want, abs=tol), got
        # every voice of a strummed chord ends together at the chord's end
        assert start + dur == pytest.approx(total, abs=tol), got


# --------------------------------------------------------------------------
# The kwarg doors: each one rolls a negative strum downward.
# --------------------------------------------------------------------------

def test_chord_negative_strum_rolls_down():
    events = convert_to_sc_events(_chord(), strum=-0.5, dur=D)
    _assert_onsets(events, DOWN_HALF)


def test_voicing_negative_strum_rolls_down():
    from klotho.tonos.chords.chord import Voicing
    v = Voicing(["1/1", "5/4", "3/2"])
    events = convert_to_sc_events(v, strum=-0.5, dur=D)
    _assert_onsets(events, DOWN_HALF)


def test_pitch_collection_as_chord_negative_strum_rolls_down():
    pc = PitchCollection.from_pitch([Pitch("C4"), Pitch("G4"), Pitch("E4")])
    events = convert_to_sc_events(pc, mode="chord", strum=-0.5, dur=D)
    _assert_onsets(events, DOWN_HALF)


def test_spectrum_negative_strum_rolls_down():
    sp = Spectrum(Pitch("C4"), [1, 2, 3])
    events = convert_to_sc_events(sp, strum=-0.5, dur=D)
    _assert_onsets(events, DOWN_HALF)


def test_chord_sequence_negative_strum_rolls_down_in_every_group():
    seq = ChordSequence([_chord(), _chord()])
    pause = 0.25
    events = _sounding(convert_to_sc_events(seq, strum=-0.5, dur=D, pause=pause))
    assert len(events) == 6
    first = [e for e in events if e["start"] < D]
    second = [e for e in events if e["start"] >= D]
    _assert_onsets(first, DOWN_HALF)
    shift = D + pause
    _assert_onsets(second, tuple(o + shift for o in DOWN_HALF), total=shift + D)


def test_shape_animation_negative_strum_rolls_down():
    payload = build_shape_payload([[100.0, 200.0, 300.0]], D, strum=-0.5)
    _assert_onsets(payload["events"], DOWN_HALF, tol=ANIM_TOL)


def test_values_below_minus_one_clamp_to_minus_one_not_to_zero():
    # The Event door clamps to [-1, 1]; -1.5 is a full down-roll, not a block.
    events = convert_to_sc_events(_chord(), strum=-1.5, dur=D)
    _assert_onsets(events, DOWN_FULL)


def test_numpy_float32_negative_strum_rolls_down_on_chord_door():
    events = convert_to_sc_events(_chord(), strum=np.float32(-0.5), dur=D)
    _assert_onsets(events, DOWN_HALF)


# --------------------------------------------------------------------------
# F12's own criterion: the Chord door and the Event door give the SAME onset
# ordering (and the same onsets) for strum = -1.
# --------------------------------------------------------------------------

def _uc_chord_events(freqs, strum):
    # tempus 1/1 at beat 1/1, bpm 30 -> one leaf lasting exactly 2.0 s.
    uc = CompositionalUnit(tempus='1/1', prolatio=(1,), beat='1/1', bpm=30)
    leaf = uc._rt.leaf_nodes[0]
    uc.set(leaf, inst='kl_tri', freq=tuple(freqs), amp=0.2, strum=strum)
    return convert_to_sc_events(uc)


def test_strum_minus_one_same_onsets_on_chord_and_event_doors():
    chord = _chord()
    freqs = [chord[i].freq for i in range(len(chord))]
    assert freqs == sorted(freqs)  # the tuple order is the ascending order

    chord_door = _onsets_by_voice(convert_to_sc_events(chord, strum=-1, dur=D))
    event_door = _onsets_by_voice(_uc_chord_events(freqs, -1))

    chord_order = sorted(range(3), key=lambda i: chord_door[i][0])
    event_order = sorted(range(3), key=lambda i: event_door[i][0])
    # highest voice first on both doors
    assert chord_order == [2, 1, 0], chord_door
    assert chord_order == event_order, (chord_door, event_door)
    for (cs, cd), (es, ed), want in zip(chord_door, event_door, DOWN_FULL):
        assert cs == pytest.approx(want, abs=1e-9)
        assert es == pytest.approx(want, abs=1e-9)
        assert cd == pytest.approx(ed, abs=1e-9)


def test_strum_minus_one_same_onsets_on_animation_and_event_doors():
    chord = _chord()
    freqs = [chord[i].freq for i in range(len(chord))]
    anim = _onsets_by_voice(build_shape_payload([freqs], D, strum=-1)["events"])
    event_door = _onsets_by_voice(_uc_chord_events(freqs, -1))
    anim_order = sorted(range(3), key=lambda i: anim[i][0])
    event_order = sorted(range(3), key=lambda i: event_door[i][0])
    assert anim_order == [2, 1, 0], anim
    assert anim_order == event_order, (anim, event_door)
    for (as_, ad), (es, ed), want in zip(anim, event_door, DOWN_FULL):
        assert as_ == pytest.approx(want, abs=ANIM_TOL)
        assert es == pytest.approx(want, abs=1e-9)
        assert ad == pytest.approx(ed, abs=ANIM_TOL)


def test_numpy_int_strum_mfield_strums_on_event_door():
    # The shared normaliser accepted only int/float, so np.int64(1) -- which the
    # chord door's clamp accepted -- read as 0 on the Event door: no strum.
    events = _uc_chord_events([261.6256, 327.032, 392.4384], np.int64(1))
    _assert_onsets(events, UP_FULL)


def test_fraction_strum_mfield_strums_on_event_door():
    events = _uc_chord_events([261.6256, 327.032, 392.4384], Fraction(-1, 2))
    _assert_onsets(events, DOWN_HALF)


# --------------------------------------------------------------------------
# The documented composition with ``dir``: the sign reverses the order of the
# voice list as ``dir`` left it, exactly as the Event door reverses its tuple.
# So ``dir='d'`` (top voice first in the list) plus a negative strum rolls up.
# --------------------------------------------------------------------------

def test_dir_down_with_negative_strum_rolls_up():
    events = convert_to_sc_events(_chord(), strum=-0.5, dir='d', dur=D)
    _assert_onsets(events, UP_HALF)


# --------------------------------------------------------------------------
# Controls: green before and after the fix (declared as such).
# --------------------------------------------------------------------------

def test_control_positive_strum_unchanged():
    events = convert_to_sc_events(_chord(), strum=0.5, dur=D)
    _assert_onsets(events, UP_HALF)


def test_control_dir_down_positive_strum_rolls_down():
    events = convert_to_sc_events(_chord(), strum=0.5, dir='d', dur=D)
    _assert_onsets(events, DOWN_HALF)


def test_control_numpy_int_strum_still_strums_on_chord_door():
    events = convert_to_sc_events(_chord(), strum=np.int64(1), dur=D)
    _assert_onsets(events, UP_FULL)


def test_control_zero_strum_is_a_block_chord():
    events = convert_to_sc_events(_chord(), strum=0, dur=D)
    _assert_onsets(events, (0.0, 0.0, 0.0))


@pytest.mark.parametrize("bad", ["0.5", 1j])
def test_control_non_real_strum_kwarg_still_raises(bad):
    with pytest.raises(TypeError):
        convert_to_sc_events(_chord(), strum=bad, dur=D)
