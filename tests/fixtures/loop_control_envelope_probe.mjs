// Probe for loop playback + control envelopes (docket NSP-1 / AUD-74).
//
// Loads the real scheduler_core.js / scheduler_score.js into a vm sandbox
// with a virtual clock and virtual timers (same approach as
// scheduler_batching_harness.mjs), plays a tiny two-note piece carrying two
// control envelopes, and records every bundle the scheduler hands the
// engine. The Python test (test_overnight_t21_loop_control_envelopes.py)
// derives its expectations by hand from the payload below.
//
// Usage: node loop_control_envelope_probe.mjs <loop> [stopAfterMs] [scripts] [payload]
//   loop: "false" | "true" | an integer cycle count (e.g. "3")
//   stopAfterMs: for loop=true, drain virtual timers only up to this time
//     ("-" for none)
//   scripts: comma-separated script paths loaded IN ORDER into one page
//     context instead of this tree's core + score extension -- simulates a
//     notebook page whose saved outputs carry other builds (version skew).
//     ("-" for the default pair)
//   payload: "notes" (default), "fx" (insert-FX automation) or "ramp"
//     (a short envelope whose final hold level lies between frames); see
//     below. A path ending in ".json" loads {events, controlData, meta} from
//     that file (a real Python payload) and plays it with the shipped
//     manifest.
//   tailPause: seconds (default 0.5)
// Prints JSON: { playStartNTP, bundles: [{ntp, addr, args, sent}], finished }
// where `sent` is the scheduler's own clock (NTP seconds) when the bundle
// was handed to the engine.

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import vm from 'node:vm';

const HERE = dirname(fileURLToPath(import.meta.url));
const SS_DIR = join(HERE, '..', '..', 'klotho', 'utils', 'playback', 'supersonic');
const NTP_EPOCH_OFFSET = 2208988800;

let virtualMs = 0;
let nextTimerId = 1;
const timers = [];
function fakeSetTimeout(fn, delay) {
  const id = nextTimerId++;
  timers.push({ id, t: virtualMs + Math.max(0, delay || 0), fn });
  return id;
}
function fakeClearTimeout(id) {
  const i = timers.findIndex((t) => t.id === id);
  if (i >= 0) timers.splice(i, 1);
}

const bundles = [];
const sonic = {
  _id: 1000,
  nextNodeId() { return this._id++; },
  send() {},
  async sync() {},
  sendOSC(bundle) {
    bundles.push({ ...bundle, sent: virtualMs / 1000 + NTP_EPOCH_OFFSET });
  },
  getMetrics() { return {}; },
};

const logs = [];
const sandbox = {
  performance: { timeOrigin: 0, now: () => virtualMs },
  setTimeout: fakeSetTimeout,
  clearTimeout: fakeClearTimeout,
  console: {
    log: (...a) => logs.push(a.join(' ')),
    warn: (...a) => logs.push(a.join(' ')),
    debug: (...a) => logs.push(a.join(' ')),
    error: (...a) => logs.push(a.join(' ')),
  },
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  DrawScheduler: class { schedule() {} clear() {} },
  SuperSonic: {
    osc: { encodeSingleBundle: (ntp, addr, args) => ({ ntp, addr, args }) },
  },
};
vm.createContext(sandbox);
const scriptList = (process.argv[4] && process.argv[4] !== '-')
  ? process.argv[4].split(',')
  : [join(SS_DIR, 'scheduler_core.js'), join(SS_DIR, 'scheduler_score.js')];
for (const script of scriptList) {
  vm.runInContext(readFileSync(script, 'utf8'), sandbox);
}

// ---- payload (the Python test hand-derives its expectations from this) ----
// e0: gated note, start 0, dur 2.   e1: percussive note, start 1, dur 0.5.
// Piece duration = max(0+2, 1+0.5) = 2 s.
// Envelope A: start 0,   dur 2, amp,       target e0 at 0   (immediate map)
// Envelope B: start 1.5, dur 1, amp + pan, target e0 at 1.5 (deferred map:
//             the envelope begins in the middle of e0's sound)
let manifest = {
  gatedSynth: { gate: 1, amp: 0.5, pan: 0, freq: 440 },
  percSynth: { amp: 0.5, freq: 440 },
};
let meta;
let events = [
  { type: 'new', id: 'e0', defName: 'gatedSynth', start: 0, dur: 2,
    releaseAfter: true, pfields: { amp: 0.5, freq: 440 } },
  { type: 'new', id: 'e1', defName: 'percSynth', start: 1, dur: 0.5,
    releaseAfter: true, pfields: { amp: 0.5, freq: 660 } },
];
const blockSize = 4;
let controlData = {
  // Envelope A's block starts at 0.1, envelope B's at 0.9.
  bufferB64: Buffer.from(new Float32Array(
    [0.1, 0.2, 0.3, 0.4, 0.9, 0.8, 0.7, 0.6]).buffer).toString('base64'),
  numFrames: 2 * blockSize,
  blockSize,
  descriptors: [
    { blockIndex: 0, start: 0, dur: 2, pfields: ['amp'],
      targets: [{ id: 'e0', startTime: 0 }] },
    { blockIndex: 1, start: 1.5, dur: 1, pfields: ['amp', 'pan'],
      targets: [{ id: 'e0', startTime: 1.5 }] },
  ],
};

// ---- "fx" payload: insert-FX automation (argv[5] === 'fx') ----
// Track 't' carries one insert, kl_reverb, uid 'fx1' (setupTracks creates
// that node and registers it under the RAW uid). Two notes on 't' at 0 and 1
// (dur 1 each, so the piece lasts 2 s). Automation set events on 'fx1' at 0
// (mix 0.0) and 1 (mix 0.5) -- the baked staircase -- and ONE envelope on
// 'mix', start 0, dur 2, target fx1 at 0, first value 0.25.
if (process.argv[5] === 'fx') {
  manifest = JSON.parse(readFileSync(join(SS_DIR, 'assets', 'manifest.json'), 'utf8'));
  meta = { groups: ['t'],
    inserts: { t: [{ uid: 'fx1', defName: 'kl_reverb', args: { mix: 0.3 } }] } };
  events = [
    { type: 'new', id: 'n0', defName: 'kl_tri', start: 0, dur: 1,
      releaseAfter: true, pfields: { amp: 0.1 }, group: 't' },
    { type: 'set', id: 'fx1', start: 0, pfields: { mix: 0.0 }, group: 't' },
    { type: 'new', id: 'n1', defName: 'kl_tri', start: 1, dur: 1,
      releaseAfter: true, pfields: { amp: 0.1 }, group: 't' },
    { type: 'set', id: 'fx1', start: 1, pfields: { mix: 0.5 }, group: 't' },
  ];
  controlData = {
    bufferB64: Buffer.from(new Float32Array(
      [0.25, 0.5, 0.75, 1.0]).buffer).toString('base64'),
    numFrames: blockSize,
    blockSize,
    descriptors: [
      { blockIndex: 0, start: 0, dur: 2, pfields: ['mix'],
        targets: [{ id: 'fx1', startTime: 0 }] },
    ],
  };
}

// ---- "ramp" payload: a short envelope whose last hold step falls BETWEEN
// frames (argv[5] === 'ramp'). One gated note e0, start 0, dur 2. One amp
// envelope, start 0, dur 0.1, block [0, 0.25, 0.5, 1.0]. __klEnvCtrl steps
// every max((numFrames / dur) * 0.03, 1) = max(4 / 0.1 * 0.03, 1) = 1.2
// frames, so the level it leaves on the bus is not the block's last frame.
if (process.argv[5] === 'ramp') {
  events = [
    { type: 'new', id: 'e0', defName: 'gatedSynth', start: 0, dur: 2,
      releaseAfter: true, pfields: { amp: 0.5, freq: 440 } },
  ];
  controlData = {
    bufferB64: Buffer.from(new Float32Array(
      [0.0, 0.25, 0.5, 1.0]).buffer).toString('base64'),
    numFrames: blockSize,
    blockSize,
    descriptors: [
      { blockIndex: 0, start: 0, dur: 0.1, pfields: ['amp'],
        targets: [{ id: 'e0', startTime: 0 }] },
    ],
  };
}

// ---- a real payload from a file (argv[5] ends in ".json") ----
if (process.argv[5] && process.argv[5].endsWith('.json')) {
  const P = JSON.parse(readFileSync(process.argv[5], 'utf8'));
  manifest = JSON.parse(readFileSync(join(SS_DIR, 'assets', 'manifest.json'), 'utf8'));
  events = P.events;
  controlData = P.controlData;
  meta = P.meta || undefined;
}

const loopArg = process.argv[2] || 'false';
const loop = loopArg === 'true' ? true : loopArg === 'false' ? false : Number(loopArg);
const stopAfterMs = (process.argv[3] && process.argv[3] !== '-')
  ? Number(process.argv[3]) : null;

const scheduler = new sandbox.BrowserScheduler({ sonic, manifest, ringTime: 0.1 });
let finished = false;
await scheduler.play(events, {
  controlData,
  meta,
  loop,
  tailPause: (process.argv[6] != null) ? Number(process.argv[6]) : 0.5,
  onFinish: () => { finished = true; },
});
const playStartNTP = scheduler._playStartNTP;

const RUNAWAY_MS = 3600 * 1000;
while (timers.length) {
  timers.sort((a, b) => a.t - b.t);
  if (stopAfterMs != null && timers[0].t > stopAfterMs) break;
  const next = timers.shift();
  virtualMs = Math.max(virtualMs, next.t);
  if (virtualMs > RUNAWAY_MS) throw new Error('virtual clock runaway');
  next.fn();
}

process.stdout.write(JSON.stringify({
  playStartNTP,
  fxNode: scheduler.nodeMap ? (scheduler.nodeMap.get('fx1') ?? null) : null,
  loopMapsSize: scheduler._loopMaps ? scheduler._loopMaps.size : null,
  ntpEpochOffset: NTP_EPOCH_OFFSET,
  bundles: bundles.map((b) => ({ ntp: b.ntp, addr: b.addr, args: b.args, sent: b.sent })),
  finished,
  logs,
}));
