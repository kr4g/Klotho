"""Loop playback: releasing looped notes from their envelope bus must neither
delay note traffic nor undo a slur's baked level.

Docket NSP-1 / AUD-74 (control envelopes while looping), the two defects
review round 3 found in the first fix (T21):

1. The first fix froze every looped note at its envelope's final level with
   an ``/n_set`` sent at NOTE-ON and due at the ENVELOPE END.  Every such
   bundle sits on the page-wide queue-load tracker until it comes due, so one
   long envelope over a long passage pins the SAFE_QUEUE_LIMIT gate and the
   scheduler delivers later NOTES after their due time (scsynth then plays
   them late, with no error).  Before the fix (loop envelopes simply
   disconnected) and in non-loop playback, no note is late.

2. That freeze also re-set a param a slur's baked ``/n_set`` had already
   unmapped (scsynth: ``/n_set`` of a mapped control removes the mapping),
   so a looped slurred note stepped to the envelope's end level at its
   release, which non-loop playback never does.

Runs the real ``scheduler_core.js`` / ``scheduler_score.js`` under Node with
a virtual clock (``fixtures/loop_control_envelope_probe.mjs``); each bundle
carries the scheduler's own clock at the moment it was handed to the engine.
"""
import base64
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

PROBE = Path(__file__).parent / "fixtures" / "loop_control_envelope_probe.mjs"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node not installed")
TOL = 1e-6


def _run(payload_path, loop, tail_pause, stop_after_ms=None):
    cmd = [node, str(PROBE), str(loop),
           "-" if stop_after_ms is None else str(stop_after_ms), "-",
           str(payload_path), str(tail_pause)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


# --------------------------------------------------------------------------
# 1. Note traffic must stay on time.
# --------------------------------------------------------------------------

_GEN = r"""
import json, sys
from klotho.thetos.composition.compositional import CompositionalUnit as UC
from klotho.dynatos import Envelope
from klotho.utils.playback.supersonic.converters import convert_to_sc_payload
from klotho.utils.playback.supersonic.engine import serialize_control_data
bars, per = 25, 16
uc = UC(span=bars, tempus='4/4', prolatio=tuple([1] * (per * bars)),
        beat='1/4', bpm=120, pfields={'amp': 0.3, 'pan': 0.0})
uc.apply_envelope(Envelope([0.1, 1.0], times=[1]), 'amp', node=uc.rt.root,
                  control=True)
pl = convert_to_sc_payload(uc)
json.dump({"events": pl["events"],
           "controlData": serialize_control_data(pl["control_data"])},
          open(sys.argv[1], "w"), default=float)
"""


@pytest.fixture(scope="module")
def long_passage(tmp_path_factory):
    """A real payload from the Python side: 400 sixteenth notes at 120 bpm
    (25 bars, 50 s) under ONE amp envelope over the whole passage,
    control=True -- an ordinary long crescendo."""
    path = tmp_path_factory.mktemp("t21r") / "long_passage.json"
    proc = subprocess.run([sys.executable, "-c", _GEN, str(path)],
                          capture_output=True, text=True, timeout=300,
                          cwd=str(Path(__file__).resolve().parents[1]))
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(path.read_text())
    notes = [e for e in payload["events"] if e["type"] == "new"]
    assert len(notes) == 400
    assert len(payload["controlData"]["descriptors"]) == 1
    return path


def _late(result, pred):
    return [(round(b["ntp"] - result["playStartNTP"], 3),
             round(b["sent"] - b["ntp"], 3), b["addr"], b["args"][:2])
            for b in result["bundles"]
            if pred(b) and b["sent"] > b["ntp"] + 1e-9]


def _is_note(b):
    return b["addr"] == "/s_new" and b["args"][0] != "__klEnvCtrl"


def _is_envelope_traffic(b):
    if b["addr"] in ("/n_map", "/c_set"):
        return True
    if b["addr"] == "/s_new" and b["args"][0] == "__klEnvCtrl":
        return True
    return b["addr"] == "/n_set" and b["args"][1] != "gate"


class TestLoopedNotesStayOnTime:
    """Expected value: zero late bundles.  That is what the scheduler
    delivers for this payload without looping and for loop playback before
    any loop-envelope wiring existed; the occupancy gate exists precisely so
    that bundles leave ahead of their due time."""

    def test_loop2_is_not_vacuous(self, long_passage):
        """Both cycles actually map their 400 notes (else 'nothing late'
        proves nothing)."""
        r = _run(long_passage, 2, 0)
        assert sum(1 for b in r["bundles"] if b["addr"] == "/n_map") == 800
        assert sum(1 for b in r["bundles"] if _is_note(b)) == 800

    def test_loop2_no_note_is_late(self, long_passage):
        late = _late(_run(long_passage, 2, 0), _is_note)
        assert late == [], "%d notes sent after their due time, first: %s" % (
            len(late), late[:3])

    def test_loop2_no_envelope_traffic_is_late(self, long_passage):
        late = _late(_run(long_passage, 2, 0), _is_envelope_traffic)
        assert late == [], "%d envelope bundles late, first: %s" % (
            len(late), late[:3])

    def test_loop_forever_no_note_is_late(self, long_passage):
        """loop=True, 110 s of virtual time: cycles 0 and 1 and the start of
        cycle 2."""
        late = _late(_run(long_passage, "true", 0, 110000), _is_note)
        assert late == [], "%d notes sent after their due time, first: %s" % (
            len(late), late[:3])


# --------------------------------------------------------------------------
# 2. A slur's baked /n_set wins over the envelope, in every cycle.
# --------------------------------------------------------------------------

def _f32_b64(values):
    return base64.b64encode(struct.pack("<%df" % len(values), *values)).decode()


def _slur_payload(path, baked, env_start, env_dur, block):
    """One kl_tri note slurred across four beats at 60 bpm, the shape
    convert_to_sc_payload gives a slur: a ``new`` event at 0 and ``set``
    events at 1, 2, 3 on the SAME id, each baking that step's amp; the last
    one releases after 1 s.  One amp envelope, control=True, targeting the
    note at ``env_start``."""
    events = [{"type": "new", "id": "s0", "defName": "kl_tri", "start": 0.0,
               "dur": 1.0, "releaseAfter": False, "pfields": {"amp": baked[0]}}]
    for i in (1, 2, 3):
        events.append({"type": "set", "id": "s0", "start": float(i),
                       "dur": 1.0, "releaseAfter": i == 3,
                       "pfields": {"amp": baked[i]}})
    control = {"bufferB64": _f32_b64(block), "numFrames": len(block),
               "blockSize": len(block),
               "descriptors": [{"blockIndex": 0, "start": env_start,
                                "dur": env_dur, "pfields": ["amp"],
                                "targets": [{"id": "s0",
                                             "startTime": env_start}]}]}
    path.write_text(json.dumps({"events": events, "controlData": control}))
    return path


def _amp_sets_per_cycle(result, cycle_dur):
    """{cycle: [(t - origin, value)]} of every /n_set amp on each cycle's
    note node, in time order."""
    p0 = result["playStartNTP"]
    spawn = {}
    for b in result["bundles"]:
        if b["addr"] == "/s_new" and b["args"][0] == "kl_tri":
            spawn[b["args"][1]] = b["ntp"] - p0
    out = {}
    for b in result["bundles"]:
        if b["addr"] != "/n_set" or b["args"][0] not in spawn:
            continue
        a = b["args"]
        k = int((spawn[a[0]] + TOL) // cycle_dur)
        for p, v in zip(a[1::2], a[2::2]):
            if p == "amp":
                t = b["ntp"] - p0 - k * cycle_dur
                out.setdefault(k, []).append((round(t, 6), round(v, 6)))
    return {k: sorted(v) for k, v in out.items()}, len(spawn)


class TestSlurBakedLevelWins:
    """Hand-derived from scsynth semantics: ``/n_set`` of a mapped control
    unmaps it, so once a slur's baked ``/n_set amp`` lands the note holds
    that baked level until its next one -- non-loop playback does exactly
    this.  Each cycle's note must therefore receive the three baked levels
    at 1, 2, 3 s into its cycle and NO other amp write (piece 4 s + 1 s
    release-after, tail pause 0, so cycle k starts at 4 k)."""

    def test_whole_phrase_slur(self, tmp_path):
        """Envelope over the whole phrase (0..4 s), crescendo 0.1 -> 0.9;
        baked steps 0.1, 0.3, 0.5, 0.7."""
        path = _slur_payload(tmp_path / "whole.json", [0.1, 0.3, 0.5, 0.7],
                             0.0, 4.0, [0.1, 0.3667, 0.6333, 0.9])
        sets, n = _amp_sets_per_cycle(_run(path, 3, 0), 4.0)
        assert n == 3
        for k in range(3):
            assert sets.get(k) == [(1.0, 0.3), (2.0, 0.5), (3.0, 0.7)], (k, sets)

    def test_envelope_starting_mid_slur(self, tmp_path):
        """Envelope from 2 s to 4 s, 0.1 -> 0.9, starting on the slur's
        third step (re-mapped there after that step's /n_set); the step at
        3 s unmaps it.  Baked steps 0.3, 0.3, 0.1, 0.5."""
        path = _slur_payload(tmp_path / "mid.json", [0.3, 0.3, 0.1, 0.5],
                             2.0, 2.0, [0.1, 0.3667, 0.6333, 0.9])
        sets, n = _amp_sets_per_cycle(_run(path, 3, 0), 4.0)
        assert n == 3
        for k in range(3):
            assert sets.get(k) == [(1.0, 0.3), (2.0, 0.1), (3.0, 0.5)], (k, sets)


# --------------------------------------------------------------------------
# 3. The loop record (which envelope each looped param follows) is bounded.
# --------------------------------------------------------------------------

class TestLoopRecordIsBounded:
    """``loop=True`` runs for ever, so the scheduler's per-param record of
    loop mappings must not grow per cycle.  Hand-derived from the probe's
    "notes" payload (one gated note e0 per 2.5 s cycle, mapped on amp and
    pan): a cycle's two records are released by the next cycle, so at any
    moment at most the two most recently scheduled cycles hold records --
    at most 4 entries, where keeping every cycle's would give 2 per cycle
    (48 after 60 s)."""

    def test_record_stays_small_over_a_minute(self):
        cmd = [node, str(PROBE), "true", "60000", "-", "notes"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stderr
        r = json.loads(proc.stdout)
        spawned = sum(1 for b in r["bundles"]
                      if b["addr"] == "/s_new" and b["args"][0] == "gatedSynth")
        assert spawned >= 24
        assert r["loopMapsSize"] is not None
        assert r["loopMapsSize"] <= 4, r["loopMapsSize"]
