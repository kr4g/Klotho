// Runs the REAL scheduler (scheduler_core.js + scheduler_score.js) on a score
// payload with a clock of its own, and prints every OSC message it sends as
// [seconds since play start, address, ...args], in sending order.
//
//   node desk_stream_probe.mjs < payload.json
//
// payload: {events, meta, controlData, manifest, ringTime, loop, stemTaps}
// Messages sent directly carry the clock's time (setup happens at or before
// 0); timestamped bundles carry their due time.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import vm from 'node:vm';

const HERE = dirname(fileURLToPath(import.meta.url));
const SS = join(HERE, '..', '..', 'klotho', 'utils', 'playback', 'supersonic');
const payload = JSON.parse(readFileSync(0, 'utf8'));

let now = 0;                    // virtual milliseconds
let timers = [];
let tid = 1;
const EPOCH = 2208988800;
const out = [];
const warnings = [];
const sonic = {
  _id: 1000,
  nextNodeId() { return this._id++; },
  send(...m) { out.push([now / 1000, ...m]); },
  sendOSC(b) { out.push([b.ntp - EPOCH, b.addr, ...b.args]); },
  async purge() {},
  async sync() {},
  getMetrics() { return {}; },
};
const sandbox = {
  performance: { timeOrigin: 0, now: () => now },
  setTimeout: (fn, ms) => { timers.push({ at: now + (ms || 0), id: tid, fn }); return tid++; },
  clearTimeout: (id) => { timers = timers.filter((t) => t.id !== id); },
  console: { log() {}, debug() {}, warn: (...a) => warnings.push(a.join(' ')),
             error: (...a) => warnings.push('ERROR ' + a.join(' ')) },
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  DrawScheduler: class { schedule() {} clear() {} },
  SuperSonic: { osc: { encodeSingleBundle: (ntp, addr, args) => ({ ntp, addr, args }) } },
  __klothoSonic: { bootConfig: { scsynthOptions: { numAudioBusChannels: 1024 } },
                   sampleMap: payload.sampleMap || {},
                   _nextBufnum: Object.keys(payload.sampleMap || {}).length },
};
vm.createContext(sandbox);
for (const f of ['scheduler_core.js', 'scheduler_score.js']) {
  vm.runInContext(readFileSync(join(SS, f), 'utf8'), sandbox);
}
const s = new sandbox.BrowserScheduler({ sonic, manifest: payload.manifest || {},
                                         ringTime: payload.ringTime ?? 5 });
const flush = () => new Promise((r) => setImmediate(r));
let error = null;
let settled = false;
let stems = null;
s.play(payload.events, { meta: payload.meta, controlData: payload.controlData,
                         loop: payload.loop || false, stemTaps: !!payload.stemTaps })
  .then(() => { settled = true; stems = s._stemLayout; },
        (e) => { settled = true; error = String(e.message); });
// Run timers in due order; awaits inside play() settle between them.
for (let i = 0; i < 200000; i++) {
  await flush();
  if (settled && timers.length === 0) break;
  if (timers.length === 0) continue;
  timers.sort((a, b) => a.at - b.at || a.id - b.id);
  const t = timers.shift();
  now = Math.max(now, t.at);
  t.fn();
}
const start = 0.1;              // STARTUP_DELAY in scheduler_core.js
console.log(JSON.stringify({
  messages: out.map(([t, ...m]) => [Math.round((t - start) * 1e6) / 1e6, ...m]),
  warnings, error, stems }));
