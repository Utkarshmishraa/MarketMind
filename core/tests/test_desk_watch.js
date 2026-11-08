// 9 Oct 2026 (user): desk watch view model + the louder sound chain + APPROACHING chime rules. SIMULATED inputs only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const fx = require(path.join(dashboard, 'alerts-fx.js'));

// ── louder sound chain with a limiter ────────────────────────────────────────────────────────────────────────────────
function fakeAudio(withCompressor = true) {
  const log = {gains: [], connects: [], oscStops: [], compressor: null, master: null};
  const param = () => ({value: 0, setValueAtTime(v) { log.gains.push(v); }, linearRampToValueAtTime(v) { log.gains.push(v); }});
  const node = kind => ({kind, connect(to) { log.connects.push([kind, to && to.kind]); }});
  const ac = {state: 'running', currentTime: 0, destination: {kind: 'destination'},
    createGain() { const n = node('gain'); n.gain = param(); return n; },
    createOscillator() { const n = node('osc'); n.frequency = {value: 0, setValueAtTime() {}, linearRampToValueAtTime() {}}; n.start = () => {}; n.stop = t => log.oscStops.push(t); return n; }};
  if (withCompressor) ac.createDynamicsCompressor = () => { const n = node('compressor'); for (const p of ['threshold', 'knee', 'ratio', 'attack', 'release']) n[p] = {value: 0}; log.compressor = n; return n; };
  return {ac, log};
}

test('louder: voices go through master gain -> limiter -> speakers, never straight to the destination; peaks never above 1', () => {
  const {ac, log} = fakeAudio();
  assert.equal(fx.synth(ac, 'siren', 1), true);
  assert.ok(log.compressor, 'a DynamicsCompressor limiter is created');
  assert.equal(log.compressor.ratio.value, 20);
  assert.equal(log.compressor.threshold.value, -6);
  assert.ok(log.connects.some(([a, b]) => a === 'compressor' && b === 'destination'));
  assert.ok(!log.connects.some(([a, b]) => a === 'gain' && b === 'destination'), 'no voice bypasses the limiter');
  const peak = Math.max(...log.gains);
  assert.ok(peak > 0.7 * 0.22 * 3, `louder than the old 0.7 x 0.22 voice (${peak})`);
  assert.ok(peak <= 1, `voice peak never above full scale (${peak})`);
  assert.equal(fx.CONFIG.loud.default_volume, undefined);   // T-909: no volume setting; full level, the system volume decides
  // the bus is made once per context
  const before = log.connects.filter(([a]) => a === 'compressor').length;
  fx.synth(ac, 'chime', 1);
  assert.equal(log.connects.filter(([a]) => a === 'compressor').length, before);
  // no compressor (old browser): master gain halved, still connected
  const old = fakeAudio(false);
  assert.equal(fx.synth(old.ac, 'coins', 1), true);
  assert.equal(old.ac.__mmBus.master.gain.value, 0.5);
});

test('the CRITICAL siren is longer and plays twice; a warn siren and other sounds play once', () => {
  assert.ok(fx.toneLength('siren') >= 2.0 && fx.toneLength('siren') <= 2.6);
  assert.equal(fx.soundTimes({sound: 'siren', severity: 'critical'}), 2);
  assert.equal(fx.soundTimes({sound: 'siren', severity: 'warn'}), 1);
  assert.equal(fx.soundTimes({sound: 'coins', severity: 'critical'}), 1);
  const {ac, log} = fakeAudio();
  fx.synth(ac, 'siren', 1, 2);
  assert.equal(log.oscStops.length, fx.TONES.siren.length * 2);
  assert.ok(Math.max(...log.oscStops) > fx.toneLength('siren') * 2, 'the second siren follows the first');
});

// ── APPROACHING: flash + chime once, coalesced, never the siren ──────────────────────────────────────────────────────
const appr = (id, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', payload: {event_type: 'APPROACHING', symbol: 'NIFTY', idea_id: `i-${id}`, contract: {underlying: 'NIFTY', option_type: 'CE'}}, ...over});

test('approaching ids: the first payload primes, each notice counts once, lapsed / TEST / other types never count', () => {
  const st = {};
  assert.deepEqual(fx.approachingIds([appr('a')], st), []);
  assert.deepEqual(fx.approachingIds([appr('a'), appr('b')], st), ['b']);
  assert.deepEqual(fx.approachingIds([appr('a'), appr('b')], st), []);
  assert.deepEqual(fx.approachingIds([appr('c', {status: 'LAPSED'}), appr('d', {test: true}), appr('e', {payload: {event_type: 'IDEA'}})], st), []);
  assert.equal(fx.CONFIG.events.APPROACHING.sound, 'chime');
  assert.equal(fx.CONFIG.events.APPROACHING.banner, false);
});

test('approaching chime: coalesced (one chime for two notices in 5 s)', () => {
  const coal = {};
  assert.equal(fx.coalesce(coal, 0, 'chime'), true);
  assert.equal(fx.coalesce(coal, 2000, 'chime'), false);                     // a second notice inside the window: no second chime
});

const M = require(path.join(dashboard, 'desk-model.js'));

// ── T-540 (T-538 D-A, user 9 Oct): the desk says why there is no index idea today ───────────────────────────────────
