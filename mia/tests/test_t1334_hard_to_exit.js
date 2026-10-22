// T-1334 (owner 22 Oct 2026 13:45: "hard to exit card should now flow into the main alerts") + T-1341 (owner ~14:00:
// "hard to exit in another [section] folded by default and watchlist can stay open instead"). A pending option entry
// blocked ONLY by its thin quote arrives in monitor.queue.items stamped hard_to_exit.entry_alert (server
// liquidity.thin_only): it chimes once like any new entry, sits in its own Hard to exit section (folded by default),
// shows the HARD TO EXIT chip and still needs a written reason to approve. SIMULATED fixtures, fixed clock.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const DASH = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(DASH, 'desk-model.js'));
const FX = require(path.join(DASH, 'alerts-fx.js'));

const NOW = Date.parse('2026-10-22T05:25:00Z');   // Thu 22 Oct 2026 10:55 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:30']}, INDEX: {continuous: ['09:15', '15:30']}}, verified: true, new_alerts_allowed: true};
const contract = {tradingsymbol: 'SIMX26OCT107PE', option_type: 'PE', lot_size: 4350, underlying: 'SIMX', strike: 107, instrument_token: 7107, expiry: '2026-10-27'};
const thinLine = 'hard to exit: volume 2 lots below minimum 100';
const card = (id, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: `SIM ${id}`, event_at: iso(1),
  payload: {symbol: 'SIMX', event_type: 'IDEA', price: 2.3, idea_id: `i-${id}`, contract, detail: {stop: 2.0, targets: [2.6]}},
  risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 2.29, ask: 2.31, as_of: iso(0.3), lot_size: 4350}, ...over});
const thin = (id, over = {}) => card(id, {hard_to_exit: {code: 'LIQUIDITY_THIN', line: thinLine, entry_alert: true},
  risk_gate: {verdict: 'BLOCK', checks: [{name: 'option_volume', status: 'FAIL'}], reasons: ['Option volume: volume 2 lots vs minimum 100']},
  approval: {state: 'OVERRIDE', never: [], min_override_chars: 10},
  liquidity: {verdict: 'THIN', bid: 2.29, ask: 2.31, as_of: iso(0.3), lot_size: 4350, volume_lots: 2, reasons: ['volume 2 lots below minimum 100']}, ...over});
const GATE = {idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: ['fo_ban', 'quote_vs_levels', 'expiry', 'market_session']}};
const src = queue => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: GATE, budget: {},
  monitor: {version: 'v1', view: 'desk', config: {}, alerts_policy: {enabled: false}, active: [], waiting: [], alerts: [],
    queue: {items: [], blocked: [], held: [], watch: [], ...queue}}});

test('newIdeaIds chimes a hard-to-exit entry alert once, never on reload', () => {
  const state = {};
  FX.newIdeaIds([], state);   // the first payload primes
  assert.deepEqual(FX.newIdeaIds([thin('H1')], state), ['H1'], 'old code dropped every risk-gate BLOCK row from the chime');
  assert.deepEqual(FX.newIdeaIds([thin('H1')], state), [], 'once per card');
  const reload = {};
  FX.newIdeaIds([thin('H2')], reload);   // a reload primes with the card already listed
  assert.deepEqual(FX.newIdeaIds([thin('H2')], reload), []);
});

test('newIdeaIds never chimes a BLOCK row without the server flag, nor a NO_QUOTE card', () => {
  const state = {};
  FX.newIdeaIds([], state);
  const blocked = thin('B1', {hard_to_exit: {code: 'LIQUIDITY_THIN', line: thinLine}});   // THIN + another failure
  assert.deepEqual(FX.newIdeaIds([blocked], state), []);
  const noQuote = thin('N1', {liquidity: {verdict: 'NO_QUOTE', reasons: ['no live quote']}});
  assert.deepEqual(FX.newIdeaIds([noQuote], state), [], 'NO_QUOTE stays deferred, flag or not');
});

test('a hard-to-exit card sits in its own section with the HARD TO EXIT chip and still needs a written reason', () => {
  const d = M.buildDesk({...src({items: [thin('H3'), card('OK3')]}), soundNote: () => 'top-ranked'}, {now: NOW});
  const row = d.byKey.get('q:H3');
  assert.equal(row.lane, 'hardexit', 'old code listed it under To decide with the GATE BLOCK chip');
  assert.deepEqual(row.chip, {text: 'HARD TO EXIT', tone: 'act'});
  assert.equal(row.approval.mode, 'override');
  assert.match(row.approval.reason, /Hard to exit: volume 2 lots below minimum 100.*written reason \(at least 10 characters/);
  assert.equal(row.hardToExit, thinLine);
  assert.match(row.soundNote, /^hard to exit · top-ranked$/);
  assert.equal(d.byKey.get('q:OK3').lane, 'approve');
  const lane = id => d.lanes.find(l => l.id === id);
  assert.equal(lane('hardexit').total, 1);
  assert.equal(lane('approve').total, 1, 'To decide keeps only the actionable entries');
  assert.match(lane('hardexit').title, /^Hard to exit · thin quote · newest 10:54$/);
  assert.equal(M.tabBadges(d.rows).all.approve, 2, 'the hard-to-exit card needs a decision too (tab badge)');
});

test('Hard to exit is folded by default, Watching and the others are open', () => {
  assert.ok(M.FOLDABLE_LANES.includes('hardexit'));
  assert.deepEqual([...M.FOLDED_BY_DEFAULT].sort(), ['ended', 'hardexit']);
  assert.deepEqual(M.LANES.map(l => l.id), ['active', 'approve', 'hardexit', 'waiting', 'watching', 'ended']);
  assert.deepEqual([...M.COLUMNS.left], ['active', 'approve', 'hardexit', 'waiting', 'watching', 'ended']);
});

test('the gate-failed counts leave the hard-to-exit alerts out', () => {
  const silenced = {by_segment: {FNO: {shown: 3, silenced: 0, by_reason: {}}}};
  const line = M.silencedLine(silenced, 'FNO', {items: [thin('H4')], blocked: [card('G4', {risk_gate: {verdict: 'BLOCK', checks: []}})], held: []});
  assert.equal(line[0].gateFailed, 1);
  assert.equal(line[0].alerted, 2);
  assert.match(line[0].why, /only failed checks are its thin quote .* alerted under Hard to exit/);
});
