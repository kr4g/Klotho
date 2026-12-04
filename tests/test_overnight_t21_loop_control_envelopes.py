"""Loop playback must keep control envelopes wired to their notes.

Docket NSP-1 / AUD-74 (one defect): while looping, the SuperSonic scheduler
rewrites every event id to ``c<k>:<id>`` -- cycle 0 included -- but the
``/n_map`` lookup compared the rewritten id against the raw target ids of the
envelope descriptors, so no note was ever mapped to an envelope bus, and the
``__klEnvCtrl`` envelope synths were only spawned in cycle 0. An envelope
across a held note did nothing at all whenever ``loop`` was on.

The run uses the real ``scheduler_core.js`` / ``scheduler_score.js`` under
Node with a virtual clock (``fixtures/loop_control_envelope_probe.mjs``).
Every expected value below is derived by hand from the probe's payload:

* e0: gated note, start 0, dur 2; e1: percussive note, start 1, dur 0.5.
  Piece duration = max(0 + 2, 1 + 0.5) = 2 s; tail pause 0.5 s, so one
  loop cycle lasts 2.5 s and cycle k starts at offset o = 2.5 k.
* Envelope A: start 0, dur 2, pfield amp, target e0 at 0.
* Envelope B: start 1.5, dur 1, pfields amp + pan, target e0 at 1.5 (it
  begins in the middle of e0, so its mapping is deferred to 1.5).

So in every cycle k the e0 node must receive ``amp -> A`` at o, and
``amp -> B`` and ``pan -> B`` at o + 1.5; envelope A's synth must spawn at
o and envelope B's at o + 1.5; e1 gets no mapping.  Musically: a looped
passage with a swell on its held note swells on every repetition.

Each cycle's envelope writes its OWN bus (see ``TestCyclesDoNotShareABus``),
so "envelope A's bus" is always read per cycle: the bus that cycle's
``__klEnvCtrl`` for block 0 writes.
"""
import json
import shutil
import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_SS = _ROOT / "klotho" / "utils" / "playback" / "supersonic"
# The build on PyPI (klotho-cac 10.18.0); same pin as test_recording.py.
RELEASED_COMMIT = "9c1646c"

import pytest

PROBE = Path(__file__).parent / "fixtures" / "loop_control_envelope_probe.mjs"
node = shutil.which("node")

CYCLE = 2.5   # piece duration 2 s + tail pause 0.5 s
TOL = 1e-6

pytestmark = pytest.mark.skipif(node is None, reason="node not installed")


def _run(loop, stop_after_ms=None, scripts=None, payload=None):
    cmd = [node, str(PROBE), str(loop),
           "-" if stop_after_ms is None else str(stop_after_ms),
           "-" if scripts is None else ",".join(str(x) for x in scripts),
           payload or "notes"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _decode(result):
    """Return (gated spawns, perc spawns, ctrl spawns, maps) with times
    relative to play start."""
    p0 = result["playStartNTP"]
    gated, perc, ctrl, maps = [], [], [], []
    for b in result["bundles"]:
        t = b["ntp"] - p0
        a = b["args"]
        if b["addr"] == "/s_new" and a[0] == "gatedSynth":
            gated.append((a[1], t))
        elif b["addr"] == "/s_new" and a[0] == "percSynth":
            perc.append((a[1], t))
        elif b["addr"] == "/s_new" and a[0] == "__klEnvCtrl":
            kv = dict(zip(a[4::2], a[5::2]))
            ctrl.append((kv["startFrame"], kv["bus"], t))
        elif b["addr"] == "/n_map":
            maps.append((a[0], a[1], a[2], t))
    # Envelope A reads block 0 (startFrame 0), envelope B block 1 (frame 4).
    # Cycle 0's buses; later cycles: _cycle_bus.
    return (gated, perc, ctrl, maps,
            _cycle_bus(ctrl, 0, 0), _cycle_bus(ctrl, 4, 0))


def _cycle_bus(ctrl, frame, k):
    """The bus written by cycle k's envelope synth for the given block."""
    got = [bus for f, bus, t in ctrl
           if f == frame and CYCLE * k - TOL <= t < CYCLE * (k + 1) - TOL]
    assert len(got) == 1, (frame, k, ctrl)
    return got[0]


def _maps_of(node_id, maps):
    return sorted((param, bus, round(t, 6)) for n, param, bus, t in maps
                  if n == node_id)


def _expected_maps(o, bus_a, bus_b):
    return sorted([("amp", bus_a, round(o, 6)),
                   ("amp", bus_b, round(o + 1.5, 6)),
                   ("pan", bus_b, round(o + 1.5, 6))])


class TestFiniteLoop:
    """``loop=3``: three cycles at offsets 0, 2.5, 5.0."""

    def test_cycle_zero_note_is_mapped_while_looping(self):
        """AUD-74's claim: even cycle 0 lost its mapping under loop."""
        gated, _, _, maps, bus_a, _ = _decode(_run(3))
        node0 = [n for n, t in gated if abs(t) < TOL]
        assert len(node0) == 1
        assert ("amp", bus_a, 0.0) in _maps_of(node0[0], maps)

    @pytest.mark.parametrize("k", [0, 1, 2])
    def test_every_cycle_maps_its_own_note(self, k):
        """NSP-1's claim: the envelopes drive the note in every cycle, each
        on the bus that cycle's own envelope synth writes."""
        gated, _, ctrl, maps, _, _ = _decode(_run(3))
        o = CYCLE * k
        nodes = [n for n, t in gated if abs(t - o) < TOL]
        assert len(nodes) == 1, gated
        assert _maps_of(nodes[0], maps) == _expected_maps(
            o, _cycle_bus(ctrl, 0, k), _cycle_bus(ctrl, 4, k))

    def test_envelope_synths_spawn_every_cycle(self):
        _, _, ctrl, _, _, _ = _decode(_run(3))
        got = sorted((f, round(t, 6)) for f, _, t in ctrl)
        want = sorted([(0, round(CYCLE * k, 6)) for k in range(3)]
                      + [(4, round(CYCLE * k + 1.5, 6)) for k in range(3)])
        assert got == want

    def test_untargeted_note_gets_no_mapping(self):
        _, perc, _, maps, _, _ = _decode(_run(3))
        assert len(perc) == 3
        for n, _ in perc:
            assert _maps_of(n, maps) == []

    def test_every_map_lands_on_a_live_node_after_its_spawn(self):
        gated, _, _, maps, _, _ = _decode(_run(3))
        spawned = dict(gated)
        assert maps, "no /n_map was sent at all"
        for n, _, _, t in maps:
            assert n in spawned
            assert t >= spawned[n] - TOL


class TestRepeatPresetsTheBus:
    """A repeated envelope must not hand the next cycle's note the level the
    previous cycle ENDED on.  Notes are added at the head of the play group,
    ahead of the envelope group, so in the block where a note and its
    envelope synth start together the note reads the bus before the synth
    writes it.  Cycle 0 is covered by the /c_set preset at setup; every
    re-spawn must re-preset the bus to the envelope's first value, at the
    re-spawn time.  First values from the probe buffer: A = 0.1, B = 0.9
    (float32)."""

    def test_respawn_presets_bus_to_first_value(self):
        result = _run(3)
        _, _, ctrl, _, _, _ = _decode(result)
        p0 = result["playStartNTP"]
        sets = sorted((b["args"][0], round(b["ntp"] - p0, 6),
                       round(b["args"][1], 5))
                      for b in result["bundles"] if b["addr"] == "/c_set")
        want = sorted(
            [(_cycle_bus(ctrl, 0, k), round(CYCLE * k, 6), 0.1) for k in (1, 2)]
            + [(_cycle_bus(ctrl, 4, k), round(CYCLE * k + 1.5, 6), 0.9)
               for k in (1, 2)])
        assert sets == want


class TestCyclesDoNotShareABus:
    """Reviewer round 1, HIGH.  A note does not stop at its gate-off: it
    RELEASES, and while it releases it is still /n_map'd to its envelope's
    bus.  The last note of cycle k releases exactly as cycle k+1 restarts the
    envelope.  If both cycles share one bus, the restart's preset (/c_set to
    the first value) and the new envelope synth yank that release tail to the
    envelope's START value -- a decrescendo's last note fades out, then
    bursts back at full level for its whole release (measured in scsynth NRT
    with kl_tri: 660 Hz energy in the first 100 ms after the restart 0.134
    against 0.000074 without looping).  Non-loop playback holds the final
    value, so the player expects the tail to stay where the envelope ended.

    Property, implementation-neutral: nothing cycle k+1 writes to a bus
    (/c_set, or an envelope synth's ``bus``) may land on a bus any node
    spawned in cycle k is mapped to."""

    @pytest.mark.parametrize("k", [0, 1])
    def test_next_cycle_never_writes_a_bus_this_cycle_reads(self, k):
        result = _run(3)
        gated, perc, ctrl, maps, _, _ = _decode(result)
        p0 = result["playStartNTP"]
        lo, hi = CYCLE * k - TOL, CYCLE * (k + 1) - TOL
        cycle_nodes = {n for n, t in gated + perc if lo <= t < hi}
        read = {bus for n, _, bus, _ in maps if n in cycle_nodes}
        assert read, "cycle %d mapped nothing" % k
        lo2, hi2 = CYCLE * (k + 1) - TOL, CYCLE * (k + 2) - TOL
        written = {bus for _, bus, t in ctrl if lo2 <= t < hi2}
        written |= {b["args"][0] for b in result["bundles"]
                    if b["addr"] == "/c_set"
                    and lo2 <= b["ntp"] - p0 < hi2}
        assert written, "cycle %d wrote nothing" % (k + 1)
        assert not (read & written), (
            "cycle %d rewrites bus(es) %s that cycle %d's notes still read"
            % (k + 1, sorted(read & written), k))

    def test_infinite_loop_alternates_too(self):
        gated, _, ctrl, maps, _, _ = _decode(_run("true", 9000))
        for frame in (0, 4):
            assert _cycle_bus(ctrl, frame, 0) != _cycle_bus(ctrl, frame, 1)


def _fx_view(result):
    """(n_set, n_map) on the insert FX node, times relative to play start."""
    p0 = result["playStartNTP"]
    fx = result["fxNode"]
    assert fx is not None, "setupTracks registered no FX node"
    sets, maps = [], []
    for b in result["bundles"]:
        a = b["args"]
        if not a or a[0] != fx:
            continue
        t = round(b["ntp"] - p0, 6)
        if b["addr"] == "/n_set":
            sets.append((t, dict(zip(a[1::2], a[2::2]))))
        elif b["addr"] == "/n_map":
            maps.append((t, a[1], a[2]))
    return sorted(sets, key=lambda x: x[0]), sorted(maps)


class TestInsertFxAutomationWhileLooping:
    """Reviewer round 1, MEDIUM.  Insert-FX automation (a SynthDefFX with
    ``apply_envelope(..., control=True)``) lowers to ``set`` events on the
    insert's uid.  setupTracks registers that node under the RAW uid, while
    the loop rewrites every event id to ``c<k>:<uid>`` -- so before the fix
    the FX got neither its baked /n_set staircase nor its /n_map in any
    cycle.  Hand-derived from the probe's "fx" payload: piece 2 s + tail
    0.5 s, so cycle k starts at o = 2.5 k; set events at o (mix 0.0) and
    o + 1 (mix 0.5); the mix envelope starts at o, so the FX is mapped
    ``mix -> <cycle k's bus>`` at o."""

    def test_fx_follows_its_automation_every_cycle(self):
        result = _run(3, payload="fx")
        sets, maps = _fx_view(result)
        p0 = result["playStartNTP"]
        ctrl = [(b["args"][11], b["args"][7], round(b["ntp"] - p0, 6))
                for b in result["bundles"]
                if b["addr"] == "/s_new" and b["args"][0] == "__klEnvCtrl"]
        want_sets = []
        want_maps = []
        for k in range(3):
            o = CYCLE * k
            want_sets += [(round(o, 6), {"mix": 0.0}),
                          (round(o + 1, 6), {"mix": 0.5})]
            want_maps.append((round(o, 6), "mix", _cycle_bus(ctrl, 0, k)))
        assert [(t, kv.get("mix")) for t, kv in sets] == \
            [(t, kv["mix"]) for t, kv in want_sets]
        assert maps == sorted(want_maps)

    def test_no_loop_unchanged(self):
        """Regression guard (green before and after)."""
        result = _run("false", payload="fx")
        sets, maps = _fx_view(result)
        p0 = result["playStartNTP"]
        bus = [b["args"][7] for b in result["bundles"]
               if b["addr"] == "/s_new" and b["args"][0] == "__klEnvCtrl"]
        assert len(bus) == 1
        assert [(t, kv.get("mix")) for t, kv in sets] == [(0.0, 0.0), (1.0, 0.5)]
        assert maps == [(0.0, "mix", bus[0])]


class TestVersionSkewInstallsThisBuild:
    """Reviewer round 1, LOW.  boot_supersonic() and non-score widgets ship
    the core WITHOUT scheduler_score.js.  Page order: this build's core
    alone, then a saved klotho-cac 10.18.0 output (core + score extension),
    then a fresh widget (core + score).  The 10.18 core no-ops; its score
    extension carries no marker newer than V2, sees none on the fresh class
    and installs; this build's extension must still install over it, or the
    page plays the released (loop-broken) mapping code."""

    def test_fresh_extension_replaces_a_released_one(self, tmp_path):
        rel = {}
        for name in ("scheduler_core.js", "scheduler_score.js"):
            try:
                src = subprocess.run(
                    ["git", "show", "%s:klotho/utils/playback/supersonic/%s"
                     % (RELEASED_COMMIT, name)],
                    capture_output=True, text=True, cwd=str(_ROOT),
                    check=True).stdout
            except (subprocess.CalledProcessError, FileNotFoundError):
                pytest.skip("%s not reachable from this checkout"
                            % RELEASED_COMMIT)
            path = tmp_path / ("released_" + name)
            path.write_text(src)
            rel[name] = path
        core, score = _SS / "scheduler_core.js", _SS / "scheduler_score.js"
        skewed = _decode(_run(3, scripts=[
            core, rel["scheduler_core.js"], rel["scheduler_score.js"],
            core, score]))
        fresh = _decode(_run(3))
        gated, _, ctrl, maps, _, _ = skewed
        node0 = [n for n, t in gated if abs(t) < TOL]
        assert len(node0) == 1
        assert _maps_of(node0[0], maps) == _expected_maps(
            0.0, _cycle_bus(ctrl, 0, 0), _cycle_bus(ctrl, 4, 0))
        assert len(maps) == len(fresh[3])


class TestInfiniteLoop:
    def test_first_two_cycles_mapped(self):
        """``loop=True``: drain 9 s of virtual time and check cycles 0 and 1
        (the scheduler queues each cycle ahead, so both are fully sent)."""
        gated, _, ctrl, maps, _, _ = _decode(_run("true", 9000))
        for k in (0, 1):
            o = CYCLE * k
            nodes = [n for n, t in gated if abs(t - o) < TOL]
            assert len(nodes) == 1, gated
            assert _maps_of(nodes[0], maps) == _expected_maps(
                o, _cycle_bus(ctrl, 0, k), _cycle_bus(ctrl, 4, k))


class TestNoLoopUnchanged:
    """Regression guard (green before and after): the non-loop path maps
    each envelope once and spawns each envelope synth once."""

    def test_single_pass(self):
        result = _run("false")
        assert result["finished"]
        gated, _, ctrl, maps, bus_a, bus_b = _decode(result)
        assert len(gated) == 1
        assert _maps_of(gated[0][0], maps) == _expected_maps(0.0, bus_a, bus_b)
        assert sorted((b, round(t, 6)) for _, b, t in ctrl) == \
            sorted([(bus_a, 0.0), (bus_b, 1.5)])


def _ordered(result):
    """Bundles as (t, arrival index, addr, args), in engine order: by time,
    and at equal times in the order they were sent (scsynth keeps equal-time
    bundles in arrival order)."""
    p0 = result["playStartNTP"]
    rows = [(round(b["ntp"] - p0, 9), i, b["addr"], b["args"])
            for i, b in enumerate(result["bundles"])]
    return sorted(rows, key=lambda r: (r[0], r[1]))


class TestReleaseTailsHoldAcrossTwoCycles:
    """Reviewer round 2, MEDIUM.  Two alternating buses keep cycle k+1 off
    the bus cycle k's notes read, but cycle k+2 comes back to that bus: it
    presets it to the envelope's FIRST value and starts a new envelope synth
    on it.  A note's release can outlast two cycles with the shipped
    SynthDefs (default releaseTime: fd_gong 10 s, fd_bell 5 s, fd_glass 4 s,
    and the kl_* defs expose releaseTime as a pfield), so the tail of
    cycle k's last note swelled back up whenever the envelope restarted two
    cycles later (scsynth NRT, kl_tri releaseTime 4: 660 Hz energy in
    [4.0, 4.5) s 0.024 against 0.002 with that traffic moved off the shared
    bus).  Non-loop playback holds a released note at the level its envelope
    ended on, and that is what a player expects of every repetition.

    Property, implementation-neutral: replay the bundles in engine order,
    tracking which bus each (node, param) reads -- /n_map sets it, /n_set of
    that param unmaps it (scsynth semantics).  Assume every note rings for
    ever (the worst case is the defect).  No write to a bus (/c_set, or an
    envelope synth's ``bus``) may land while a node spawned in an EARLIER
    cycle still reads that bus."""

    @pytest.mark.parametrize("loop,stop", [(3, None), ("true", 9000)])
    def test_no_later_cycle_writes_a_bus_an_earlier_note_reads(self, loop, stop):
        result = _run(loop, stop)
        gated, perc, _, _, _, _ = _decode(result)
        spawn_cycle = {n: int((t + TOL) // CYCLE) for n, t in gated + perc}
        reads = {}
        violations = []
        writes = 0
        for t, _, addr, a in _ordered(result):
            if addr == "/n_map":
                reads[(a[0], a[1])] = a[2]
            elif addr == "/n_set":
                for param in a[1::2]:
                    reads.pop((a[0], param), None)
            bus = None
            if addr == "/c_set":
                bus = a[0]
            elif addr == "/s_new" and a[0] == "__klEnvCtrl":
                bus = dict(zip(a[4::2], a[5::2]))["bus"]
            if bus is None:
                continue
            writes += 1
            cyc = int((t + TOL) // CYCLE)
            for (n, param), b in reads.items():
                if b == bus and spawn_cycle.get(n, cyc) < cyc:
                    violations.append((t, bus, n, param, spawn_cycle[n]))
        assert writes >= 6, "the probe wrote too few buses to test anything"
        assert not violations, (
            "(time, bus, node, param, node's cycle): a later cycle rewrites "
            "a bus an earlier cycle's note still reads: %s" % violations[:6])

    # The release of a looped note may land anywhere between its envelope's
    # end (from then on the bus holds the final level, so freezing the param
    # there changes nothing audible) and the next write to that bus (cycle
    # k+2 restarting the envelope).  Only the LEVEL and that window are
    # pinned; the time inside it is an implementation choice.  Cycle k's
    # release first matters in cycle k+2, so the last cycle needs none.
    # (Revised in T21r: the T21 round-2 version pinned the release AT the
    # envelope end, which forced the release bundles to be queued for the
    # whole envelope -- review round 3, late notes.)

    def test_held_level_is_where_the_envelope_ended(self):
        """Hand-derived from the "notes" payload.  e0's amp is driven by
        envelope A from 0, then by B from 1.5 (the later /n_map wins), so
        what e0 finally reads, for amp and pan alike, is envelope B.  B
        starts at 1.5 and lasts 1 s, so it ends at o + 2.5 in cycle k, and
        cycle k+2 rewrites its bus at o + 2 * 2.5 + 1.5 = o + 6.5.
        Its block is [0.9, 0.8, 0.7, 0.6]; __klEnvCtrl runs a Line over
        frames 4..7 and holds every max(4 / 1 * 0.03, 1) = 1 frame, so it
        leaves frame 7 = 0.6 on the bus.  Envelope A must NOT freeze amp:
        that would cut e0 off B."""
        result = _run(3)
        gated, _, _, _, _, _ = _decode(result)
        for k in range(2):
            o = CYCLE * k
            node = [n for n, t in gated if abs(t - o) < TOL]
            assert len(node) == 1
            sets = sorted((p, round(v, 5), t)
                          for t, _, addr, a in _ordered(result)
                          if addr == "/n_set" and a[0] == node[0]
                          for p, v in zip(a[1::2], a[2::2]) if p != "gate")
            assert [(p, v) for p, v, _ in sets] == [("amp", 0.6), ("pan", 0.6)], (k, sets)
            for _, _, t in sets:
                assert o + 2.5 - TOL <= t < o + 6.5 - TOL, (k, sets)

    def test_held_level_between_frames(self):
        """Hand-derived from the "ramp" payload: block [0, 0.25, 0.5, 1.0],
        dur 0.1 s.  The hold step is max(4 / 0.1 * 0.03, 1) = 1.2 frames;
        the Line ends at frame 3, so the last held position is
        floor(3 / 1.2) * 1.2 = 2.4, read with linear interpolation (BufRd
        interpolation 2): 0.5 + 0.4 * (1.0 - 0.5) = 0.7 -- not the block's
        last frame, 1.0.  Window: from the envelope end o + 0.1 to cycle
        k+2's restart at o + 5.0."""
        result = _run(3, payload="ramp")
        gated = [(a[1], t) for t, _, addr, a in _ordered(result)
                 if addr == "/s_new" and a[0] == "gatedSynth"]
        assert len(gated) == 3
        for k, (n, t0) in enumerate(sorted(gated, key=lambda g: g[1])[:2]):
            o = CYCLE * k
            sets = sorted((p, round(v, 5), t)
                          for t, _, addr, a in _ordered(result)
                          if addr == "/n_set" and a[0] == n
                          for p, v in zip(a[1::2], a[2::2]) if p != "gate")
            assert [(p, v) for p, v, _ in sets] == [("amp", 0.7)], (k, sets)
            assert o + 0.1 - TOL <= sets[0][2] < o + 5.0 - TOL, (k, sets)

    def test_no_loop_sends_no_hold(self):
        """Regression guard (green before and after): without looping the
        bus is never rewritten during play, so nothing is frozen."""
        result = _run("false")
        gated, _, _, _, _, _ = _decode(result)
        extra = [a for _, _, addr, a in _ordered(result)
                 if addr == "/n_set" and a[0] == gated[0][0]
                 and a[1::2] != ["gate"]]
        assert extra == []
