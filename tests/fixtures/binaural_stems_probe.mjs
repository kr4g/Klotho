// Behavioral probe for binaural stem taps.
//
// Loads the REAL scheduler_core.js / scheduler_score.js into a vm sandbox
// against a fake `sonic` that records every OSC message, builds a spatial
// score's topology, then asks for stem taps with and without the binaural
// option. Every assertion in tests/test_binaural_stems.py is about messages
// the shipped sources actually send.
//
// --src <dir> loads the two sources from somewhere else, which is how the
// A/B against the pre-change checkout is run: the plain (non-binaural) stem
// transcript must be identical, message for message.
//
// Usage: node binaural_stems_probe.mjs <scenario> [--src <dir>]
//
//   plain        a 4-speaker track and a stereo track; setupStemTaps() with
//                no options -- the transcript that must not move
//   binaural     the same score, setupStemTaps({ binaural: true })
//   no_geometry  a labels-only array asked for binaural stems: no decoder
//                is possible, so the taps fall back to routers with a warning
//   core_play    the whole play() path with { stemTaps, binauralStems }, so
//                the option is proven plumbed through scheduler_core.js
//   nrt          --payload FILE --manifest FILE [--binaural]: a REAL lowered
//                payload (straight out of converters.py); setupTracks, the
//                stem taps, then every `new` event bundled at its own start
//                time. The full message log comes back for an NRT render
//                (tests/test_binaural_stems_nrt.py), so the audio that is
//                measured went through the topology the shipped sources
//                actually build.
//
// Prints one JSON object.

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import vm from 'node:vm';

const HERE = dirname(fileURLToPath(import.meta.url));
const argv = process.argv.slice(2);
const scenario = argv[0];
const srcIx = argv.indexOf('--src');
const SS_DIR = srcIx !== -1
  ? argv[srcIx + 1]
  : join(HERE, '..', '..', 'klotho', 'utils', 'playback', 'supersonic');

const CORE_SRC = readFileSync(join(SS_DIR, 'scheduler_core.js'), 'utf8');
const SCORE_SRC = readFileSync(join(SS_DIR, 'scheduler_score.js'), 'utf8');

const log = [];
const warnings = [];
let virtualMs = 0;

const sonic = {
  _id: 1000,
  nextNodeId() { return this._id++; },
  send(...args) { log.push({ k: 'send', msg: args }); },
  sendOSC(bundle) { log.push({ k: 'bundle', ...bundle }); },
  purge() {},
  async sync() { log.push({ k: 'sync' }); },
  getMetrics() { return {}; },
};

const sandbox = {
  performance: { timeOrigin: 0, now: () => virtualMs },
  setTimeout: () => 1,
  clearTimeout: () => {},
  console: {
    log: () => {}, debug: () => {}, error: () => {},
    warn: (...a) => { warnings.push(a.join(' ')); },
  },
  atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  DrawScheduler: class { schedule() {} clear() {} },
  SuperSonic: {
    osc: { encodeSingleBundle: (ntp, addr, args) => ({ ntp, addr, args }) },
  },
  __klothoSonic: {
    bootConfig: { scsynthOptions: { numAudioBusChannels: 1024 } },
    _nextBufnum: 7,
  },
  __klothoSynthdefAssets: {
    '__busRouter': 'x', '__busRouterMonitor': 'x', '__chainLimiter': 'x',
    '__klEnvCtrl': 'x', 'kl_tri': 'x',
    '__busRouter1': 'x', '__busRouter4': 'x', '__busRouter6': 'x',
    '__busRouter8': 'x', '__busRouter12': 'x', '__busRouter16': 'x',
    '__busRouter24': 'x', '__busRouter32': 'x',
    '__spatialDecode1': 'x', '__spatialDecode2': 'x', '__spatialDecode4': 'x',
    '__spatialDecode6': 'x', '__spatialDecode8': 'x', '__spatialDecode12': 'x',
    '__spatialDecode16': 'x', '__spatialDecode24': 'x', '__spatialDecode32': 'x',
  },
};
vm.createContext(sandbox);
vm.runInContext(CORE_SRC, sandbox);
vm.runInContext(SCORE_SRC, sandbox);

function newScheduler() {
  return new sandbox.BrowserScheduler({
    sonic,
    manifest: { kl_tri: { amp: 0.5, gate: 1 } },
    ringTime: 0.1,
  });
}

function coefficients(width) {
  const flat = [];
  for (let lane = 0; lane < width; lane++) {
    flat.push(0.001 * lane, 0.002 * lane, 1 - 0.01 * lane, 0.9 - 0.01 * lane,
      18000 - 100 * lane, 17000 - 100 * lane);
  }
  return flat;
}

function arrayMeta(name, width, { geometry = true } = {}) {
  const labels = [];
  for (let i = 0; i < width; i++) labels.push('S' + (i + 1));
  const entry = {
    name, labels, width,
    positions: null, units: null, speedOfSound: null, decoder: null,
  };
  if (geometry) {
    entry.positions = labels.map((_, i) => [i, 0]);
    entry.units = 'meters';
    entry.speedOfSound = 343.0;
    entry.decoder = {
      kind: 'binaural', listener: [0, 0], facing: 'north', headHalf: 0.09,
      fields: ['delay_l', 'delay_r', 'gain_l', 'gain_r',
        'shadow_l_hz', 'shadow_r_hz'],
      stride: 6, maxDelay: 0.33, coefficients: coefficients(width),
      travel: 1.0, shadowIldDb: 0.0,
      travelDelays: labels.map((_, i) => 0.001 * i),
    };
  }
  return entry;
}

// A spatial track beside a stereo one: the two kinds of stem a binaural
// pass has to decode.
function mixedMeta({ geometry = true } = {}) {
  return {
    groups: ['array', 'keys'],
    spatial: {
      arrays: { hall: arrayMeta('hall', 4, { geometry }) },
      tracks: { array: { array: 'hall', width: 4 } },
    },
  };
}

const sNews = () => log.filter((m) => m.k === 'send' && m.msg[0] === '/s_new')
  .map((m) => m.msg);

function describeTaps(s) {
  // Every /s_new placed addAfter (3) a router node: the taps.
  const routers = new Set(Object.values(s._trackMap).map((t) => t.routerNode));
  return sNews()
    .filter((m) => m[3] === 3 && routers.has(m[4]))
    .map((m) => {
      const o = { def: m[1], after: m[4] };
      for (let i = 5; i < m.length; i += 2) o[m[i]] = m[i + 1];
      return o;
    });
}

const out = { scenario, srcDir: SS_DIR };

async function run() {
  if (scenario === 'plain' || scenario === 'binaural') {
    const s = newScheduler();
    await s.setupTracks(mixedMeta(), 900);
    const before = log.length;
    const layout = scenario === 'binaural'
      ? s.setupStemTaps({ binaural: true })
      : s.setupStemTaps();
    out.layout = layout;
    out.taps = describeTaps(s);
    out.tapLog = log.slice(before);
    out.routers = {
      array: s._trackMap.array.routerNode, keys: s._trackMap.keys.routerNode,
    };
    out.fxBuses = { array: s._trackMap.array.fxBus, keys: s._trackMap.keys.fxBus };
    out.geometryBufnum = s._geomPreload ? s._geomPreload.bufnum : null;
    out.warnings = warnings;

  } else if (scenario === 'no_geometry') {
    const s = newScheduler();
    await s.setupTracks(mixedMeta({ geometry: false }), 900);
    out.layout = s.setupStemTaps({ binaural: true });
    out.taps = describeTaps(s);
    out.geometryBufnum = s._geomPreload ? s._geomPreload.bufnum : null;
    out.warnings = warnings;

  } else if (scenario === 'core_play') {
    const s = newScheduler();
    const events = [
      { type: 'new', id: 'e1', defName: 'kl_tri', start: 0.0, dur: 0.5,
        releaseAfter: true, group: 'array', speaker: 'S3', speakerLane: 2,
        pfields: { amp: 0.5 } },
      { type: 'new', id: 'e2', defName: 'kl_tri', start: 0.5, dur: 0.5,
        releaseAfter: true, group: 'keys', pfields: { amp: 0.5 } },
    ];
    await s.play(events, {
      meta: mixedMeta(), stemTaps: true, binauralStems: true,
      onFinish: () => {},
    });
    out.layout = s._stemLayout ?? null;
    out.taps = describeTaps(s);
    out.warnings = warnings;

  } else if (scenario === 'nrt') {
    const payloadIx = argv.indexOf('--payload');
    const manifestIx = argv.indexOf('--manifest');
    const payload = JSON.parse(readFileSync(argv[payloadIx + 1], 'utf8'));
    const manifest = manifestIx !== -1
      ? JSON.parse(readFileSync(argv[manifestIx + 1], 'utf8')) : {};
    const binaural = argv.includes('--binaural');
    const s = new sandbox.BrowserScheduler({ sonic, manifest, ringTime: 0.1 });
    // A real score group, as play() makes one: the render needs every
    // target to exist, not just to be named.
    s._createScoreGroup();
    await s.setupTracks(payload.meta, s._scoreGroupId);
    s._playStartNTP = 0;
    out.layout = s.setupStemTaps({ binaural });
    for (const e of payload.events) {
      if (e.type === 'new') s._bundleNew(e, e.start);
    }
    out.log = log;
    out.geometryBufnum = s._geomPreload ? s._geomPreload.bufnum : null;
    out.warnings = warnings;

  } else {
    process.stderr.write('unknown scenario ' + scenario + '\n');
    process.exit(2);
  }
  process.stdout.write(JSON.stringify(out));
}

run().catch((e) => {
  process.stdout.write(JSON.stringify({ scenario, error: String(e && e.message || e) }));
});
