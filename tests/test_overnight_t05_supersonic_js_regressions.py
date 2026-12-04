"""Regression tests for the three JavaScript fixes of dbf39f9 (docket AF35-28,
contract F10).

Each fix was verified by hand at review time and then had no automated
coverage at all: reverting ``draw.js`` and ``scheduler_score.js`` left the full
suite green with an unchanged pass count, and ``draw.js`` had never been
executed by a test, because every Node fixture stubs it as
``class { schedule() {} clear() {} }``. These tests run the REAL sources under
Node (``fixtures/supersonic_js_regressions_probe.mjs``). Every test below whose
name does not end in ``_unchanged`` (apart from the naming check described at
the end) is a guard: it goes red when its fix is reverted. The three fixes:

* AUD-75 (``scheduler_score.js``): a control envelope declared over several
  pfields drove only the first; the rest kept the staircase baked at lowering
  time while ``uc.events`` reported them as enveloped.
* AUD-126 (``scheduler_score.js``): with no ``__klothoSonic`` stash on the page,
  the spatial geometry table and the control-envelope buffer both took bufnum
  0, and the second ``/b_alloc`` replaced the first buffer.
* AUD-180 (``draw.js``): the requestAnimationFrame loop never idled once a
  widget had played, and a ``clear()`` + ``schedule()`` restart left one extra
  concurrent loop per restart.

Expected values are hand-derived from the scenario inputs (frame boundaries
are multiples of the probe's 16 ms frame; envelope targets and geometry
coefficients are the payload the probe sends), never captured from the code.

The tests whose names end in ``_unchanged`` are controls: they pass on the
pre-fix code too. They guard the fixes against over-widening, and the draw.js
controls also show that draw.js now runs under test at all.

For AUD-180 the naming is checked, not trusted:
``TestDrawGuardsAreNamedForWhatTheyGuard`` runs every draw test against the
pre-fix draw.js from git history (skipped where that history is absent). For
AUD-75 and AUD-126 it was checked by hand, by reverting each fix's hunks of
dbf39f9 alone; the pre-fix ``scheduler_score.js`` reverts both fixes at once,
so a whole-file check could not tell their guards apart.
"""
import functools
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROBE = Path(__file__).parent / "fixtures" / "supersonic_js_regressions_probe.mjs"
REPO = Path(__file__).resolve().parents[1]
SS_DIR = REPO / "klotho" / "utils" / "playback" / "supersonic"
FIX_COMMIT = "dbf39f92539fd694ca854623996737022eac8882"  # dbf39f9: the three JS fixes

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


@functools.lru_cache(maxsize=None)
def _run(scenario, ss_dir=None):
    """Run one probe scenario; ``ss_dir`` loads the JavaScript from elsewhere.

    A probe crash raises RuntimeError, not AssertionError, so the naming check
    below cannot count a crash as a guard going red. A KLOTHO_SS_DIR left in the
    caller's environment is dropped, so the guards always run this tree's code.
    """
    env = {k: v for k, v in os.environ.items() if k != "KLOTHO_SS_DIR"}
    if ss_dir is not None:
        env["KLOTHO_SS_DIR"] = str(ss_dir)
    proc = subprocess.run(["node", str(PROBE), scenario],
                          capture_output=True, text=True, timeout=60, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"probe {scenario!r} exited {proc.returncode}:\n{proc.stderr}")
    return json.loads(proc.stdout)


def _first_frame_at_or_after(t_ms, frame_ms):
    """The browser runs a rAF callback on the first frame boundary >= t."""
    return math.ceil(t_ms / frame_ms) * frame_ms


# --------------------------------------------------------------------------
# AUD-180: draw.js on its own
# --------------------------------------------------------------------------

class TestDrawSchedulerIdles:
    """Callbacks at 30, 10 and 20 ms (scheduled out of order); 16 ms frames."""

    def test_every_callback_fires_once_in_time_order_on_its_frame_unchanged(self):
        # Control: draw.js executed for real, and delivery is what the pre-fix
        # loop did too: 10 ms -> frame 16; 20 and 30 ms -> frame 32.
        r = _run("draw_idle")
        assert [(f["t"], f["at"]) for f in r["fired"]] == [(10, 16), (20, 32), (30, 32)]

    def test_loop_stops_rearming_on_the_frame_that_drains_the_queue(self):
        # The last callback runs on the 32 ms frame; that tick must not re-arm.
        r = _run("draw_idle")
        drain = next(f for f in r["frames"] if f["at"] == 32)
        assert drain["pendingAfter"] == 0

    def test_no_tick_runs_once_the_queue_is_empty(self):
        # 38 more frames (48 .. 640 ms) with nothing queued: zero ticks, not one
        # no-op per frame for as long as the page stays open.
        r = _run("draw_idle")
        later = [f for f in r["frames"] if f["at"] > 32]
        assert len(later) == 38
        assert sum(f["ticks"] for f in later) == 0

    def test_schedule_after_idle_rearms_the_loop_unchanged(self):
        # Idling must lose nothing: a callback scheduled at idle + 50 ms
        # (160 + 50 = 210) still fires, on the 224 ms frame.
        r = _run("draw_rearm_after_idle")
        assert r["idleAt"] == 160 and r["secondDue"] == 210
        assert [(f["t"], f["at"]) for f in r["fired"]] == [(10, 16), (210, 224)]

    def test_rearmed_loop_idles_again_after_its_callback(self):
        r = _run("draw_rearm_after_idle")
        later = [f for f in r["frames"] if f["at"] > 224]
        assert later and sum(f["ticks"] for f in later) == 0


class TestDrawSchedulerRestart:
    """play()'s restart path: drawScheduler.clear() then re-schedule."""

    def test_four_restarts_in_one_frame_leave_one_loop(self):
        # One piece's loop armed, then clear()+schedule() four times inside a
        # single frame. Every stale tick must retire when it next runs, so after
        # each frame at most ONE tick is armed for the next (it was five).
        r = _run("draw_restart_race")
        after = [f for f in r["frames"] if f["at"] > r["raceAt"]]
        assert max(f["pendingAfter"] for f in after) == 1

    def test_restart_race_fires_only_the_last_schedule_once_unchanged(self):
        r = _run("draw_restart_race")
        assert r["fired"] == ["restart3"]

    def test_restart_race_loop_idles_after_its_callback(self):
        # The survivor fires at 500 ms -> the 512 ms frame, then stops.
        r = _run("draw_restart_race")
        assert _first_frame_at_or_after(r["dueMs"], r["frameMs"]) == 512
        later = [f for f in r["frames"] if f["at"] > 512]
        assert later and sum(f["ticks"] for f in later) == 0

    def test_restart_from_inside_a_callback_leaves_one_loop(self):
        # The tick that ran the restarting callback must retire instead of
        # re-arming beside the loop the restart started.
        r = _run("draw_restart_from_callback")
        assert max(f["pendingAfter"] for f in r["frames"]) == 1

    def test_restart_from_inside_a_callback_fires_both_unchanged(self):
        r = _run("draw_restart_from_callback")
        assert r["fired"] == ["first", "second"]


class TestDrawSchedulerUnderTheScheduler:
    """The real DrawScheduler driven by the real BrowserScheduler.play():
    three notes at 0, 0.5 and 1.0 s, each carrying a timeline _stepIndex."""

    def test_on_event_fires_for_every_step_on_its_onset_frame_unchanged(self):
        # Control: the real play() reaches the real draw.js, and each step's
        # onEvent lands on its onset frame, as it did before the fix.
        r = _run("draw_with_scheduler")
        start = r["playStartPerfMs"]
        expected = [(i, _first_frame_at_or_after(start + s * 1000, r["frameMs"]))
                    for i, s in enumerate(r["starts"])]
        assert [(e["step"], e["at"]) for e in r["onEvent"]] == expected

    def test_draw_loop_is_idle_after_the_piece_finishes(self):
        # A natural finish does not call drawScheduler.clear(), so the loop
        # has to idle on its own: nothing ticks after the last onEvent frame,
        # through finish, ring-out, idle and on to the 4 s horizon.
        r = _run("draw_with_scheduler")
        assert r["finishAt"] is not None and r["idleAt"] is not None
        last_draw = r["onEvent"][-1]["at"]
        later = [f for f in r["frames"] if f["at"] > last_draw]
        assert later[-1]["at"] >= 4000
        assert sum(f["ticks"] for f in later) == 0


DRAW_CLASSES = (TestDrawSchedulerIdles, TestDrawSchedulerRestart,
                TestDrawSchedulerUnderTheScheduler)


def _pre_fix_draw_js():
    git = shutil.which("git")
    if git is None:
        pytest.skip("git not available")
    proc = subprocess.run(
        [git, "-C", str(REPO), "show",
         f"{FIX_COMMIT}^:klotho/utils/playback/supersonic/draw.js"],
        capture_output=True, text=True)
    if proc.returncode != 0:
        pytest.skip(f"pre-fix draw.js not in this checkout's history: {proc.stderr.strip()}")
    return proc.stdout


class TestDrawGuardsAreNamedForWhatTheyGuard:
    """The module docstring's naming claim, checked for AUD-180 rather than
    trusted: with draw.js taken from before dbf39f9 and every other source
    current, each draw test not named ``_unchanged`` goes red and each
    ``_unchanged`` control stays green."""

    def test_pre_fix_draw_js_turns_exactly_the_non_control_tests_red(
            self, tmp_path, monkeypatch):
        old = _pre_fix_draw_js()
        assert "_epoch" not in old  # the pre-fix loop: no restart epoch
        for js in SS_DIR.glob("*.js"):
            shutil.copy(js, tmp_path / js.name)
        (tmp_path / "draw.js").write_text(old)
        monkeypatch.setattr(sys.modules[__name__], "_run",
                            functools.partial(_run, ss_dir=str(tmp_path)))
        red, green = [], []
        for cls in DRAW_CLASSES:
            for name in sorted(n for n in vars(cls) if n.startswith("test_")):
                try:
                    getattr(cls(), name)()
                except AssertionError:
                    red.append(name)
                else:
                    green.append(name)
        assert red and green
        guards_that_stay_green = [n for n in green if not n.endswith("_unchanged")]
        controls_that_go_red = [n for n in red if n.endswith("_unchanged")]
        assert guards_that_stay_green == []
        assert controls_that_go_red == []


# --------------------------------------------------------------------------
# AUD-75: one control envelope, several pfields
# --------------------------------------------------------------------------

def _maps_for(r, freq):
    node = next(s["node"] for s in r["sNew"] if s["freq"] == freq)
    return node, [m for m in r["nMaps"] if m["node"] == node]


class TestControlEnvelopeMapsEveryPfield:
    """One descriptor over ['amp', 'pan'] targeting two notes: e0 (onset 0,
    envelope wired at its onset) and e1 (onset 0.5 s, envelope wired 0.75 s
    into the piece, i.e. deferred)."""

    def test_onset_wired_note_maps_every_declared_pfield(self):
        r = _run("envelope_new_multi")
        _, maps = _maps_for(r, 440)
        assert sorted(m["param"] for m in maps) == ["amp", "pan"]

    def test_onset_wired_mappings_ride_the_notes_own_timestamp(self):
        r = _run("envelope_new_multi")
        onset = next(s["ntp"] for s in r["sNew"] if s["freq"] == 440)
        _, maps = _maps_for(r, 440)
        assert len(maps) == 2
        assert all(m["ntp"] == pytest.approx(onset, abs=1e-9) for m in maps)

    def test_deferred_note_maps_every_declared_pfield_at_the_envelope_start(self):
        # e0 starts at 0, so its /s_new timestamp is the piece origin; the
        # envelope reaches e1 at origin + 0.75 s, and BOTH pfields move then.
        r = _run("envelope_new_multi")
        origin = next(s["ntp"] for s in r["sNew"] if s["freq"] == 440)
        _, maps = _maps_for(r, 550)
        assert sorted((m["param"], round(m["ntp"] - origin, 6)) for m in maps) == [
            ("amp", 0.75), ("pan", 0.75)]

    def test_every_mapping_reads_the_envelopes_own_bus(self):
        # One descriptor -> one control bus, preset by exactly one /c_set.
        r = _run("envelope_new_multi")
        assert len(r["cSets"]) == 1
        bus = r["cSets"][0]["bus"]
        assert len(r["nMaps"]) == 4
        assert {m["bus"] for m in r["nMaps"]} == {bus}

    def test_insert_fx_automation_maps_every_declared_pfield(self):
        # The OTHER /n_map emitter (_bundleSet): an FX knob pair automated by
        # one envelope over ['mix', 'room'].
        r = _run("envelope_set_multi")
        assert len(r["fxNodes"]) == 1
        fx = r["fxNodes"][0]
        assert sorted(m["param"] for m in r["nMaps"] if m["node"] == fx) == ["mix", "room"]

    def test_single_pfield_maps_exactly_that_one_unchanged(self):
        r = _run("envelope_new_single")
        assert sorted((m["node"], m["param"]) for m in r["nMaps"]) == sorted(
            (s["node"], "amp") for s in r["sNew"])

    def test_descriptor_without_pfields_defaults_to_amp_unchanged(self):
        r = _run("envelope_new_default")
        assert sorted((m["node"], m["param"]) for m in r["nMaps"]) == sorted(
            (s["node"], "amp") for s in r["sNew"])


# --------------------------------------------------------------------------
# AUD-126: one buffer-number cursor
# --------------------------------------------------------------------------

NO_STASH_ORDERS = ["bufnum_no_stash_bridge_order", "bufnum_no_stash_bare_play"]


class TestBufnumCursor:
    """A stale page (no __klothoSonic stash) playing a 4-speaker array, which
    needs a geometry table (4 frames x 6 channels), plus one control envelope
    (8 frames x 1 channel).

    Two upload orders, because a shared bufnum makes whichever buffer is
    allocated FIRST the victim of the second /b_alloc:

    * bridge order -- ``_animation_bridge.js`` uploads the envelope at widget
      init, before play(); the geometry upload in setupTracks then replaces it,
      and the envelope synth reads speaker coefficients as levels.
    * bare play -- setupTracks (geometry) runs before setupControlEnvelopes, so
      the envelope upload replaces the geometry and the decoder reads envelope
      samples as speaker positions.

    The distinct-bufnum test is a guard in both orders. Each buffer-content
    test is a guard only in the order that made its buffer the victim; in the
    other order that buffer was allocated second and survived even before the
    fix, so there it is an ``_unchanged`` control.
    """

    @pytest.mark.parametrize("scenario", NO_STASH_ORDERS)
    def test_no_stash_geometry_and_envelope_get_distinct_bufnums(self, scenario):
        r = _run(scenario)
        assert r["stashPresent"] is False
        assert sorted((a[1], a[2]) for a in r["allocs"]) == [(4, 6), (8, 1)]
        assert len({a[0] for a in r["allocs"]}) == 2

    @staticmethod
    def _assert_decoder_reads_the_geometry_table(r):
        # The decoder's buffer must hold the speaker geometry it was given,
        # not envelope samples written over it.
        buf = r["decoderBuffer"]
        assert (buf["frames"], buf["channels"]) == (4, 6)
        assert buf["data"] == pytest.approx(r["expectedGeometry"])

    @staticmethod
    def _assert_envelope_reads_its_own_samples(r):
        buf = r["envelopeBuffer"]
        assert (buf["frames"], buf["channels"]) == (8, 1)
        assert buf["data"] == pytest.approx(r["expectedEnvelope"])

    def test_no_stash_decoder_reads_the_geometry_table_in_bare_play(self):
        self._assert_decoder_reads_the_geometry_table(_run("bufnum_no_stash_bare_play"))

    def test_no_stash_decoder_reads_the_geometry_table_in_bridge_order_unchanged(self):
        self._assert_decoder_reads_the_geometry_table(_run("bufnum_no_stash_bridge_order"))

    def test_no_stash_envelope_reads_its_own_samples_in_bridge_order(self):
        self._assert_envelope_reads_its_own_samples(_run("bufnum_no_stash_bridge_order"))

    def test_no_stash_envelope_reads_its_own_samples_in_bare_play_unchanged(self):
        self._assert_envelope_reads_its_own_samples(_run("bufnum_no_stash_bare_play"))

    def test_two_widgets_without_a_stash_get_distinct_envelope_buffers(self):
        # Two widgets on one stale page: each envelope buffer lives as long as
        # its widget, so sharing a bufnum means one plays the other's curve.
        r = _run("bufnum_two_widgets_no_stash")
        assert r["bufnums"][0] != r["bufnums"][1]
        for buf, expected in zip(r["buffers"], r["expected"]):
            assert buf["data"] == pytest.approx(expected)

    def test_stash_cursor_is_shared_with_the_sample_loader_unchanged(self):
        # Samples 0..2 already loaded; then geometry, a sample, an envelope.
        # Six distinct buffers (the three samples plus the three new ones), and
        # the stash cursor left above all of them for the next sample.
        r = _run("bufnum_with_stash_and_samples")
        new = [r["geometry"], r["sample"], r["envelope"]]
        assert None not in new
        assert len(set(new + r["preexisting"])) == 6
        assert r["stashNext"] > max(new)
