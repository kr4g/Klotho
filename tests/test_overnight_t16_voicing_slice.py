"""A forward slice of a Voicing is a Voicing (docket AF1-14, contract F25).

Ruling ON-4 (PROVISIONAL, projects/overnight-2026-12-03/RULINGS.md, awaiting
Ryan):

1. A forward slice (``v[a:b]``, ``v[a:b:k]`` with k > 0) returns a Voicing
   that carries the source's ``dedupe``, ``equave``, ``interval_type`` and
   ``reference_pitch``. An empty slice returns an empty Voicing.
2. A negative-step slice raises ValueError. The message says a Voicing has
   no written voice order and names ``v.degrees[::-1]`` and a top-down
   arpeggio. ON-4's text spells it ``play(v, arp=True, direction='d')``,
   but the playback kwargs read only ``dir=`` (docket AUD-71), so that
   call rises. The message names ``play(v, arp=True, dir='d')``, and a
   test runs the named call and checks that it falls.
3. Sequence indexing (``v[[i, j]]``, ``v[Contour(...)]``, numpy arrays) is
   unchanged: an index-ordered RelativePitchCollection.

Every expected value below is derived by hand from the source degrees: a
Voicing stores its degrees sorted, so a forward slice of them is already
sorted and equals the plain list slice of ``.degrees``. Transposition by
9/8 multiplies each degree by 9/8.

Tests marked CONTROL pass on the unfixed code as well. They guard the
fix against rebuilding the Voicing with defaults (C4, the octave, ratios)
or widening into the sequence branch.
"""
from fractions import Fraction as F

import numpy as np
import pytest

from klotho.tonos.chords.chord import Voicing
from klotho.tonos.pitch.pitch_collections import RelativePitchCollection
from klotho.tonos.pitch import Contour


def _doubled():
    # The row's own example: a unison doubling kept by dedupe=False.
    return Voicing(['1/1', '1/1', '3/2'], dedupe=False)


# ---------------------------------------------------------------------------
# Part 1 -- a forward slice is a Voicing that keeps the source's policy
# ---------------------------------------------------------------------------

class TestAForwardSliceIsAVoicing:

    def test_a_slice_is_a_voicing(self):
        assert type(_doubled()[0:3]) is Voicing

    def test_a_partial_slice_is_a_voicing(self):
        assert type(_doubled()[1:]) is Voicing

    def test_a_stepped_forward_slice_is_a_voicing(self):
        v = Voicing(['1/1', '5/4', '3/2', '2/1', '5/2'])
        assert type(v[::2]) is Voicing

    def test_a_stepped_forward_slice_takes_every_kth_voice(self):
        # CONTROL. Sorted degrees [1, 5/4, 3/2, 2, 5/2]; indices 0, 2, 4.
        v = Voicing(['1/1', '5/4', '3/2', '2/1', '5/2'])
        assert v[::2].degrees == [F(1), F(3, 2), F(5, 2)]

    def test_the_slice_is_honest_about_its_degrees(self):
        # CONTROL (the row: "the slice is honest").
        assert _doubled()[0:3].degrees == [F(1), F(1), F(3, 2)]


class TestTheSliceKeepsTheDoubling:
    """The row's four measured losses, made true."""

    def test_as_voicing_of_a_slice_keeps_the_doubling(self):
        assert _doubled()[0:3].as_voicing().degrees == [F(1), F(1), F(3, 2)]

    def test_from_collection_of_a_slice_keeps_the_doubling(self):
        assert Voicing.from_collection(_doubled()[0:3]).degrees == [
            F(1), F(1), F(3, 2)]

    def test_a_two_voice_unison_slice_survives_as_voicing(self):
        # degrees[0:2] = [1, 1].
        assert _doubled()[0:2].as_voicing().degrees == [F(1), F(1)]

    def test_the_policy_survives_the_next_two_hops(self):
        # The lane's objection to smuggling _dedupe onto a base instance:
        # it would survive one hop and then vanish. Slice -> transpose ->
        # as_voicing must still be three voices: [1, 1, 3/2] * 9/8.
        moved = _doubled()[0:3].transpose('9/8').as_voicing()
        assert moved.degrees == [F(9, 8), F(9, 8), F(27, 16)]

    def test_a_stepped_slice_of_a_doubled_voicing_keeps_its_doubling(self):
        # Sorted [1, 1, 1, 3/2]; indices 0 and 2 -> [1, 1].
        v = Voicing(['1/1', '1/1', '1/1', '3/2'], dedupe=False)
        assert v[0:3:2].as_voicing().degrees == [F(1), F(1)]

    def test_cents_mode_slice_keeps_the_doubling(self):
        # Sorted [0, 0, 700] cents; degrees[0:2] = [0, 0].
        v = Voicing([0.0, 0.0, 700.0], 'cents', dedupe=False)
        assert v[0:2].as_voicing().degrees == [0.0, 0.0]

    def test_a_dedupe_true_source_gives_a_voicing_with_the_same_degrees(self):
        # A deduping source has no duplicates to lose, so the slice is the
        # plain list slice: [1, 5/4, 3/2][1:3] = [5/4, 3/2].
        s = Voicing(['1/1', '5/4', '3/2'])[1:3]
        assert type(s) is Voicing
        assert s.degrees == [F(5, 4), F(3, 2)]


class TestTheSliceKeepsEquaveModeAndRoot:
    """CONTROLS against a fix that rebuilds the Voicing with defaults."""

    def test_a_tritave_voicing_slice_keeps_the_tritave(self):
        # equave=3 in ratios mode is the tritave, stored as Fraction(3).
        v = Voicing(['1/1', '3/2', '3/1', '9/2'], equave=3)
        assert v[1:3].equave == F(3)

    def test_a_cents_voicing_slice_stays_in_cents(self):
        v = Voicing([0.0, 400.0, 700.0, 1200.0], 'cents')
        assert v[1:3]._interval_type_mode == 'cents'

    def test_a_cents_voicing_slice_keeps_a_cents_equave(self):
        # Bohlen-Pierce tritave written in cents.
        v = Voicing([0.0, 400.0, 700.0], 'cents', equave=1901.955)
        assert v[0:2].equave == pytest.approx(1901.955)

    def test_a_slice_keeps_a_non_default_reference_pitch(self):
        # A3 = 220 Hz; degree 5/4 over A3 sounds 275 Hz.
        v = Voicing(['1/1', '5/4', '3/2'], reference_pitch='A3')
        s = v[1:3]
        assert s.reference_pitch.freq == pytest.approx(220.0)
        assert s[0].freq == pytest.approx(275.0)


class TestEmptySlices:

    def test_an_empty_slice_is_an_empty_voicing(self):
        s = _doubled()[2:1]
        assert type(s) is Voicing
        assert len(s) == 0

    def test_a_slice_of_an_empty_voicing_is_an_empty_voicing(self):
        s = Voicing([], dedupe=False)[:]
        assert type(s) is Voicing
        assert len(s) == 0


# ---------------------------------------------------------------------------
# Part 2 -- a negative-step slice is refused
# ---------------------------------------------------------------------------

class TestANegativeStepSliceIsRefused:

    def test_a_reversed_slice_raises_value_error(self):
        with pytest.raises(ValueError):
            _doubled()[::-1]

    def test_an_explicit_negative_step_raises_value_error(self):
        with pytest.raises(ValueError):
            _doubled()[2:0:-1]

    def test_a_numpy_negative_step_raises_value_error(self):
        with pytest.raises(ValueError):
            _doubled()[::np.int64(-1)]

    def test_the_message_says_a_voicing_has_no_written_voice_order(self):
        with pytest.raises(ValueError, match=r'no written voice order'):
            _doubled()[::-1]

    def test_the_message_names_the_reversed_degrees(self):
        with pytest.raises(ValueError, match=r'v\.degrees\[::-1\]'):
            _doubled()[::-1]

    def test_the_message_names_a_descending_arpeggio(self):
        with pytest.raises(ValueError, match=r"play\(v, arp=True, [^)]*\)"):
            _doubled()[::-1]

    def test_the_advised_arpeggio_really_plays_top_down(self, monkeypatch):
        # Review round 1: the advice must work, not only be spelled right.
        # ON-4's text named direction='d', which play() accepted and then
        # ignored (extract_convert_kwargs reads only dir=, AUD-71), so the
        # "top-down" arpeggio rose. Run the call the message names, through
        # play() itself, and check the order it sounds in.
        import ast
        import re
        import klotho.utils.playback.supersonic as ss
        from klotho.utils.playback import play

        with pytest.raises(ValueError) as info:
            _doubled()[::-1]
        call = re.search(r"play\(v,[^)]*\)", str(info.value)).group(0)
        node = ast.parse(call, mode='eval').body
        advised = {k.arg: ast.literal_eval(k.value) for k in node.keywords}

        class _Recorder:
            def __init__(self, events, **_):
                self.events = events

            def display(self):
                return self.events

        monkeypatch.setattr(ss, 'SuperSonicEngine', _Recorder)
        # Three distinct voices over C4 (440 * 2**(-9/12) Hz): 1/1, 5/4,
        # 3/2. Top-down is 3/2 first, then 5/4, then 1/1.
        c4 = 440 * 2 ** (-9 / 12)
        events = play(Voicing(['1/1', '5/4', '3/2']), **advised)
        heard = [e['pfields']['freq']
                 for e in sorted(events, key=lambda e: e['start'])
                 if 'freq' in e.get('pfields', {})]
        assert heard == pytest.approx([c4 * 3 / 2, c4 * 5 / 4, c4])

    def test_a_zero_step_is_still_refused(self):
        # CONTROL: Python's own rule for list slices.
        with pytest.raises(ValueError):
            _doubled()[::0]


# ---------------------------------------------------------------------------
# Part 3 -- sequence indexing is unchanged (CONTROLS)
# ---------------------------------------------------------------------------

class TestSequenceIndexingIsUnchanged:

    def test_a_list_index_is_still_a_relative_collection(self):
        assert type(_doubled()[[2, 0, 1]]) is RelativePitchCollection

    def test_a_list_index_keeps_the_written_index_order(self):
        # [1, 1, 3/2] at indices 2, 0, 1 -> [3/2, 1, 1], NOT sorted.
        assert _doubled()[[2, 0, 1]].degrees == [F(3, 2), F(1), F(1)]

    def test_a_contour_index_keeps_its_order(self):
        v = Voicing(['1/1', '5/4', '3/2', '2/1'])
        s = v[Contour([3, 0, 2])]
        assert type(s) is RelativePitchCollection
        assert s.degrees == [F(2), F(1), F(3, 2)]

    def test_a_numpy_index_keeps_its_order(self):
        v = Voicing(['1/1', '5/4', '3/2', '2/1'])
        s = v[np.array([1, 0])]
        assert type(s) is RelativePitchCollection
        assert s.degrees == [F(5, 4), F(1)]

    def test_a_repeated_index_is_still_a_repeated_degree(self):
        v = Voicing(['1/1', '5/4', '3/2'])
        assert v[[0, 0, 2]].degrees == [F(1), F(1), F(3, 2)]


# ---------------------------------------------------------------------------
# Part 5 -- the downstream consequences the ruling records as breaking
# ---------------------------------------------------------------------------

class TestDownstreamDoorsNowSeeAVoicing:

    def test_play_routes_a_slice_to_the_chord_handler(self):
        # ON-4 part 5, SILENT: play(v[a:b]) now sounds a block chord. The
        # chord handler is the one Chord and Voicing already use; the
        # catch-all collection handler plays a melody by default.
        from klotho.utils.playback._converter_base import dispatch_convert
        handlers = {
            'chord': lambda obj, **kw: 'chord',
            'pitch_collection': lambda obj, **kw: 'pitch_collection',
        }
        assert dispatch_convert(_doubled()[0:2], {}, handlers) == 'chord'

    def test_set_pfields_accepts_a_slice_as_a_chord(self):
        # ON-4 part 5: a Voicing freq value becomes a tuple of its member
        # Pitches. [1, 1] over C4 -> two C4s.
        from klotho.thetos.composition.compositional import (
            _coerce_set_pfield_value)
        value = _coerce_set_pfield_value('freq', _doubled()[0:2])
        assert isinstance(value, tuple)
        assert [p.freq for p in value] == pytest.approx(
            [261.6255653005986, 261.6255653005986])
