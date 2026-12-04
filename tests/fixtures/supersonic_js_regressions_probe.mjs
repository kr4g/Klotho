// Behavioural probe for the three JavaScript fixes of dbf39f9 (docket AF35-28,
// contract F10). Each one was verified by hand at review time and had no
// automated coverage: reverting draw.js and scheduler_score.js left the whole
// suite green, and draw.js itself had never been executed by a test (every
// other Node fixture stubs it as `class { schedule() {} clear() {} }`).
//
//   AUD-75   a control envelope declared over several pfields must /n_map
//            EVERY one of them, not just the first (scheduler_score.js).
//   AUD-126  the spatial geometry table and the control-envelope buffer must
//            draw their scsynth bufnums from ONE page-global cursor, so a page
//            with no __klothoSonic stash cannot hand bufnum 0 to both
//            (scheduler_score.js).
//   AUD-180  DrawScheduler's requestAnimationFrame loop must idle once its
//            queue drains, and a clear()+schedule() restart must leave ONE
//            loop running, not one per restart (draw.js).
//
// Loads the REAL draw.js / scheduler_core.js / scheduler_score.js (and, for one
// scenario, _lifecycle.js) into a vm sandbox with a single virtual clock that
// drives performance.now(), setTimeout and requestAnimationFrame together. The
// mock engine models the two scsynth behaviours these fixes are about: /n_map
// bundles are recorded as sent, and buffers are a real store -- /b_alloc on a
// bufnum that already exists REPLACES it (scsynth frees and reallocates), and
// /b_setn writes into it -- so a bufnum collision shows up as the wrong numbers
// in the buffer a synth reads, which is what it does to the music.
//
// Usage: node supersonic_js_regressions_probe.mjs <scenario>
// Prints one JSON object; every assertion lives in
// tests/test_overnight_t05_supersonic_js_regressions.py.
// KLOTHO_SS_DIR, when set, loads the JavaScript from that directory instead of
// klotho/utils/playback/supersonic/ (the test file uses it to run its draw
// tests against the pre-fix draw.js).

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import vm from 'node:vm';

const HERE = dirname(fileURLToPath(import.meta.url));
const SS_DIR = process.env.KLOTHO_SS_DIR
  || join(HERE, '..', '..', 'klotho', 'utils', 'playback', 'supersonic');
const src = (name) => readFileSync(join(SS_DIR, name), 'utf8');

const scenario = process.argv[2];

// ---- one virtual clock for timers AND animation frames ---------------------

const FRAME_MS = 16;
let virtualMs = 0;
let nextTimerId = 1;
const timers = [];
let rafPending = [];
let nextRafId = 1;
const frameLog = [];        // one entry per frame: how many rAF ticks ran

function fakeSetTimeout(fn, delay) {
  const id = nextTimerId++;
  timers.push({ id, t: virtualMs + Math.max(0, delay || 0), fn });
  return id;
}
function fakeClearTimeout(id) {
  const i = timers.findIndex((t) => t.id === id);
  if (i >= 0) timers.splice(i, 1);
}
function fakeRequestAnimationFrame(cb) {
  const id = nextRafId++;
  rafPending.push({ id, cb });
  return id;
}
// Run every callback registered for THIS frame. A callback that re-arms lands
// in the next frame's list, exactly as the browser does it.
function runFrame() {
  const due = rafPending;
  rafPending = [];
  for (const r of due) r.cb(virtualMs);
  frameLog.push({ at: virtualMs, ticks: due.length, pendingAfter: rafPending.length });
  return due.length;
}
const flush = () => new Promise((r) => setImmediate(r));

// Advance frame by frame up to `untilMs`, firing every timer due before each
// frame boundary first (microtasks flushed after each, so the scheduler's async
// teardown chain can progress and arm its own timers).
async function drive(untilMs) {
  while (virtualMs < untilMs) {
    const frameAt = (Math.floor(virtualMs / FRAME_MS) + 1) * FRAME_MS;
    for (;;) {
      timers.sort((a, b) => (a.t - b.t) || (a.id - b.id));
      if (!timers.length || timers[0].t > frameAt) break;
      const next = timers.shift();
      virtualMs = Math.max(virtualMs, next.t);
      next.fn();
      await flush();
    }
    virtualMs = frameAt;
    runFrame();
    await flush();
  }
}

// ---- mock engine -----------------------------------------------------------

const sends = [];           // sonic.send(...) argument lists
const bundles = [];         // sonic.sendOSC(bundle) payloads: { ntp, addr, args }
const buffers = new Map();  // bufnum -> { frames, channels, data }
const inListeners = new Set();

const sonic = {
  _id: 1000,
  nextNodeId() { return this._id++; },
  send(addr, ...args) {
    sends.push([addr, ...args]);
    if (addr === '/b_alloc') {
      const [bufnum, frames, channels] = args;
      buffers.set(bufnum, {
        frames, channels: channels || 1,
        data: new Array(frames * (channels || 1)).fill(0),
      });
    } else if (addr === '/b_setn') {
      const [bufnum, offset, count, ...vals] = args;
      const b = buffers.get(bufnum);
      if (b) {
        for (let i = 0; i < count; i++) {
          if (offset + i < b.data.length) b.data[offset + i] = Math.fround(vals[i]);
        }
      }
    } else if (addr === '/b_free') {
      buffers.delete(args[0]);
    } else if (addr === '/sync') {
      queueMicrotask(() => { for (const cb of [...inListeners]) cb(['/synced', args[0]]); });
    }
  },
  sendOSC(bundle) { bundles.push(bundle); },
  on(evt, cb) { if (evt === 'in') inListeners.add(cb); return () => inListeners.delete(cb); },
  off(evt, cb) { inListeners.delete(cb); },
  async sync() {},
  purge() { return Promise.resolve(); },
  async loadSample(bufnum, bytes) { sends.push(['__loadSample', bufnum]); },
  getMetrics() { return {}; },
};

// ---- sandbox ---------------------------------------------------------------

const sandbox = {
  performance: { timeOrigin: 0, now: () => virtualMs },
  setTimeout: fakeSetTimeout,
  clearTimeout: fakeClearTimeout,
  requestAnimationFrame: fakeRequestAnimationFrame,
  console: { log: () => {}, warn: () => {}, debug: () => {}, error: () => {} },
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  Uint8Array, ArrayBuffer, Float32Array,
  SuperSonic: { osc: { encodeSingleBundle: (ntp, addr, args) => ({ ntp, addr, args }) } },
};
vm.createContext(sandbox);

function loadDraw() { vm.runInContext(src('draw.js'), sandbox); }
function loadSchedulers() {
  loadDraw();
  vm.runInContext(src('scheduler_core.js'), sandbox);
  vm.runInContext(src('scheduler_score.js'), sandbox);
}

const MANIFEST = {
  percSynth: { amp: 0.5, pan: 0.0, freq: 440 },
  gatedSynth: { gate: 1, amp: 0.5, freq: 440 },
  fxDef: { mix: 0.3, room: 0.5 },
  kl_tri: { amp: 0.5, freq: 440 },
};
function newScheduler() {
  return new sandbox.BrowserScheduler({ sonic, manifest: MANIFEST, ringTime: 0.1 });
}

// A control-data payload: one envelope per descriptor, `blockSize` frames each,
// with DISTINCT sample values so a misread buffer is visible.
function controlData(descriptors, blockSize, seed) {
  const n = descriptors.length * blockSize;
  const floats = new Float32Array(n);
  for (let i = 0; i < n; i++) floats[i] = Math.fround(seed + 0.01 * (i + 1));
  return {
    payload: {
      bufferB64: Buffer.from(floats.buffer).toString('base64'),
      numFrames: n,
      blockSize,
      descriptors,
    },
    floats: Array.from(floats),
  };
}

// A plausible binaural geometry table: six fields per lane, distinct per lane
// (same shape as tests/fixtures/spatial_routing_probe.mjs).
function coefficients(width) {
  const flat = [];
  for (let lane = 0; lane < width; lane++) {
    flat.push(0.001 * lane, 0.002 * lane, 1 - 0.01 * lane, 0.9 - 0.01 * lane,
      18000 - 100 * lane, 17000 - 100 * lane);
  }
  return flat;
}
function spatialMeta(width) {
  const labels = [];
  for (let i = 0; i < width; i++) labels.push('S' + (i + 1));
  return {
    groups: ['array'],
    spatial: {
      arrays: {
        hall: {
          name: 'hall', labels, width,
          positions: labels.map((_, i) => [i, 0]), units: 'meters', speedOfSound: 343.0,
          decoder: {
            kind: 'binaural', listener: [0, 0], facing: 0.0, headHalf: 0.09,
            fields: ['delay_l', 'delay_r', 'gain_l', 'gain_r', 'shadow_l_hz', 'shadow_r_hz'],
            stride: 6, maxDelay: 0.33, coefficients: coefficients(width),
          },
        },
      },
      tracks: { array: { array: 'hall', width } },
    },
  };
}

const sNewBundles = () => bundles.filter((b) => b.addr === '/s_new');
const nMapBundles = () => bundles.filter((b) => b.addr === '/n_map')
  .map((b) => ({ ntp: b.ntp, node: b.args[0], param: b.args[1], bus: b.args[2] }));
const cSets = () => sends.filter((m) => m[0] === '/c_set').map((m) => ({ bus: m[1], value: m[2] }));
function argOf(args, key) {
  const i = args.indexOf(key);
  return i === -1 ? null : args[i + 1];
}
function bufferDump(bufnum) {
  const b = buffers.get(bufnum);
  return b ? { frames: b.frames, channels: b.channels, data: b.data } : null;
}

const out = { scenario, frameMs: FRAME_MS };

// ---- AUD-180: draw.js on its own -------------------------------------------

if (scenario === 'draw_idle') {
  loadDraw();
  const ds = new sandbox.DrawScheduler();
  const fired = [];
  // Out of order on purpose: the queue is a sorted insert.
  for (const t of [30, 10, 20]) ds.schedule(() => fired.push({ t, at: virtualMs }), t);
  for (let f = 0; f < 40; f++) { virtualMs += FRAME_MS; runFrame(); }
  out.fired = fired;
  out.frames = frameLog;
  out.runningAfter = ds._running;

} else if (scenario === 'draw_rearm_after_idle') {
  loadDraw();
  const ds = new sandbox.DrawScheduler();
  const fired = [];
  ds.schedule(() => fired.push({ t: 10, at: virtualMs }), 10);
  for (let f = 0; f < 10; f++) { virtualMs += FRAME_MS; runFrame(); }
  out.idleAt = virtualMs;
  const due = virtualMs + 50;
  out.secondDue = due;
  ds.schedule(() => fired.push({ t: due, at: virtualMs }), due);
  for (let f = 0; f < 20; f++) { virtualMs += FRAME_MS; runFrame(); }
  out.fired = fired;
  out.frames = frameLog;

} else if (scenario === 'draw_restart_race') {
  // play()'s restart path calls drawScheduler.clear() and then re-schedules
  // the new piece's visuals. Four restarts inside one frame -- a user
  // hammering the play button -- with the first piece's loop still armed.
  loadDraw();
  const ds = new sandbox.DrawScheduler();
  const fired = [];
  ds.schedule(() => fired.push('stale'), 500);
  virtualMs += FRAME_MS; runFrame();
  for (let k = 0; k < 4; k++) {
    ds.clear();
    ds.schedule(() => fired.push('restart' + k), 500);
  }
  out.raceAt = virtualMs;
  for (let f = 0; f < 60; f++) { virtualMs += FRAME_MS; runFrame(); }
  out.fired = fired;
  out.frames = frameLog;
  out.dueMs = 500;

} else if (scenario === 'draw_restart_from_callback') {
  // The same restart, issued from INSIDE a draw callback (an onEvent handler
  // that restarts playback): the tick that ran the callback must retire.
  loadDraw();
  const ds = new sandbox.DrawScheduler();
  const fired = [];
  ds.schedule(() => {
    fired.push('first');
    ds.clear();
    ds.schedule(() => fired.push('second'), 200);
  }, 20);
  for (let f = 0; f < 30; f++) { virtualMs += FRAME_MS; runFrame(); }
  out.fired = fired;
  out.frames = frameLog;
  out.secondDue = 200;

// ---- AUD-180, end to end: the real DrawScheduler under the real scheduler --

} else if (scenario === 'draw_with_scheduler') {
  loadSchedulers();
  const s = newScheduler();
  const starts = [0.0, 0.5, 1.0];
  const events = starts.map((st, i) => ({
    type: 'new', id: 'e' + i, defName: 'percSynth', start: st, dur: 0.4,
    _stepIndex: i, pfields: { amp: 0.5, freq: 440 + i },
  }));
  const onEvent = [];
  let finishAt = null;
  let idleAt = null;
  await s.play(events, {
    onEvent: (step) => onEvent.push({ step, at: virtualMs }),
    onFinish: () => { finishAt = virtualMs; },
    onIdle: () => { idleAt = virtualMs; },
  });
  out.playStartPerfMs = s._playStartPerfMs;
  await drive(4000);
  out.starts = starts;
  out.onEvent = onEvent;
  out.finishAt = finishAt;
  out.idleAt = idleAt;
  out.frames = frameLog;

// ---- AUD-75: one envelope, several pfields ---------------------------------

} else if (scenario === 'envelope_new_multi' || scenario === 'envelope_new_single'
           || scenario === 'envelope_new_default') {
  loadSchedulers();
  const s = newScheduler();
  // e0 is wired at its own onset; e1's envelope starts 0.25 s into the note,
  // so its mappings are deferred to that instant.
  const events = [
    { type: 'new', id: 'e0', defName: 'percSynth', start: 0.0, dur: 1.0,
      pfields: { amp: 0.5, pan: 0.0, freq: 440 } },
    { type: 'new', id: 'e1', defName: 'percSynth', start: 0.5, dur: 1.0,
      pfields: { amp: 0.5, pan: 0.0, freq: 550 } },
  ];
  const pf = scenario === 'envelope_new_multi' ? ['amp', 'pan']
    : scenario === 'envelope_new_single' ? ['amp'] : null;
  const desc = {
    blockIndex: 0, start: 0.0, dur: 1.5,
    targets: [{ id: 'e0', startTime: 0.0 }, { id: 'e1', startTime: 0.75 }],
  };
  if (pf) desc.pfields = pf;
  const cd = controlData([desc], 8, 0.1);
  await s.play(events, { controlData: cd.payload });
  out.playStartNTP = s._playStartNTP;
  await drive(4000);
  out.declaredPfields = pf;
  out.targets = desc.targets;
  out.eventStarts = { e0: 0.0, e1: 0.5 };
  out.sNew = sNewBundles().filter((b) => b.args[0] === 'percSynth')
    .map((b) => ({ ntp: b.ntp, node: b.args[1], freq: argOf(b.args, 'freq') }));
  out.nMaps = nMapBundles();
  out.cSets = cSets();

} else if (scenario === 'envelope_set_multi') {
  // Insert-FX automation: the FX synth exists before the piece starts, so its
  // envelope is wired by _bundleSet, the OTHER /n_map emitter.
  loadSchedulers();
  const s = newScheduler();
  const events = [
    { type: 'set', id: 'fx1', defName: null, start: 0.0, pfields: { mix: 0.2, room: 0.4 } },
    { type: 'new', id: 'e0', defName: 'percSynth', start: 0.0, dur: 1.0, group: 't',
      pfields: { amp: 0.5, freq: 440 } },
  ];
  const desc = {
    blockIndex: 0, start: 0.0, dur: 1.0, pfields: ['mix', 'room'],
    targets: [{ id: 'fx1', startTime: 0.0 }],
  };
  const cd = controlData([desc], 8, 0.2);
  const meta = { groups: ['t'], inserts: { t: [{ defName: 'fxDef', uid: 'fx1', args: {} }] } };
  await s.play(events, { controlData: cd.payload, meta });
  await drive(3000);
  out.declaredPfields = desc.pfields;
  out.fxNodes = sends.filter((m) => m[0] === '/s_new' && m[1] === 'fxDef').map((m) => m[2]);
  out.nMaps = nMapBundles();
  out.cSets = cSets();

// ---- AUD-126: one bufnum cursor --------------------------------------------

} else if (scenario === 'bufnum_no_stash_bridge_order'
           || scenario === 'bufnum_no_stash_bare_play') {
  // A page with no __klothoSonic stash (an engine booted by an output saved
  // before 10.16), playing a score with BOTH a speaker array (geometry table)
  // and a control envelope. Two orderings, because each exposes the other
  // buffer as the victim of a shared bufnum:
  //   bridge_order  _animation_bridge.js uploads the envelope buffer at widget
  //                 init, BEFORE play(); setupTracks then uploads geometry.
  //   bare_play     play() alone: setupTracks (geometry) runs before
  //                 setupControlEnvelopes (envelope).
  loadSchedulers();
  delete sandbox.__klothoSonic;
  const s = newScheduler();
  const events = [
    { type: 'new', id: 'e0', defName: 'kl_tri', start: 0.0, dur: 1.0, group: 'array',
      speakerLane: 0, speaker: 'S1', pfields: { amp: 0.3, freq: 220 } },
  ];
  const desc = { blockIndex: 0, start: 0.0, dur: 1.0, pfields: ['amp'],
    targets: [{ id: 'e0', startTime: 0.0 }] };
  const cd = controlData([desc], 8, 0.3);
  if (scenario === 'bufnum_no_stash_bridge_order') {
    s.preloadControlBuffer(cd.payload);
    await flush();
  }
  await s.play(events, { controlData: cd.payload, meta: spatialMeta(4) });
  await drive(3000);
  out.stashPresent = sandbox.__klothoSonic != null;
  out.allocs = sends.filter((m) => m[0] === '/b_alloc').map((m) => m.slice(1));
  const dec = sends.find((m) => m[0] === '/s_new' && String(m[1]).startsWith('__spatialDecode'));
  out.decoderBufnum = dec ? argOf(dec, 'bufnum') : null;
  const env = sNewBundles().find((b) => b.args[0] === '__klEnvCtrl');
  out.envelopeBufnum = env ? argOf(env.args, 'bufnum') : null;
  out.expectedGeometry = coefficients(4).map(Math.fround);
  out.expectedEnvelope = cd.floats;
  out.decoderBuffer = out.decoderBufnum == null ? null : bufferDump(out.decoderBufnum);
  out.envelopeBuffer = out.envelopeBufnum == null ? null : bufferDump(out.envelopeBufnum);

} else if (scenario === 'bufnum_two_widgets_no_stash') {
  // Two widgets on one stale page, each uploading its control-envelope buffer
  // at ensureReady time. The buffer lives as long as its widget.
  loadSchedulers();
  delete sandbox.__klothoSonic;
  const a = newScheduler();
  const b = newScheduler();
  const desc = { blockIndex: 0, start: 0.0, dur: 1.0, pfields: ['amp'], targets: [] };
  const cdA = controlData([desc], 8, 0.4);
  const cdB = controlData([desc], 8, 0.7);
  await a.preloadControlBuffer(cdA.payload);
  await b.preloadControlBuffer(cdB.payload);
  await flush();
  out.bufnums = [a._ctrlPreload.bufnum, b._ctrlPreload.bufnum];
  out.expected = [cdA.floats, cdB.floats];
  out.buffers = out.bufnums.map(bufferDump);

} else if (scenario === 'bufnum_with_stash_and_samples') {
  // A current page: the stash exists and the sample loader in _lifecycle.js
  // draws from the same __klothoSonic._nextBufnum. Three samples are already
  // loaded (bufnums 0..2); a geometry table, a sample and an envelope buffer
  // are then allocated in that interleaved order.
  loadSchedulers();
  vm.runInContext(src('_lifecycle.js'), sandbox);
  sandbox.__klothoSonic = { instance: sonic, sampleMap: { a: 0, b: 1, c: 2 }, _nextBufnum: 3 };
  const s = newScheduler();
  await s.setupTracks(spatialMeta(4), 900);
  const geom = s._geomPreload ? s._geomPreload.bufnum : null;
  await sandbox.KlothoEngineLifecycle.loadSamples(sonic, {
    d: { b64: Buffer.from('RIFF').toString('base64') },
  });
  const desc = { blockIndex: 0, start: 0.0, dur: 1.0, pfields: ['amp'], targets: [] };
  const cd = controlData([desc], 8, 0.5);
  await s.preloadControlBuffer(cd.payload);
  const sampleD = sandbox.__klothoSonic.sampleMap.d;
  out.preexisting = [0, 1, 2];
  out.geometry = geom;
  out.sample = sampleD;
  out.envelope = s._ctrlPreload ? s._ctrlPreload.bufnum : null;
  out.stashNext = sandbox.__klothoSonic._nextBufnum;

} else {
  throw new Error('unknown scenario: ' + scenario);
}

process.stdout.write(JSON.stringify(out));
