// T-1334 / T-1341, revised by the owner 22 Oct ~15:15 (T-1348): "lets skip hard to exit trades as those are risky, keep on
// left menu but folded at the footer bar". A pending option entry blocked ONLY by its thin quote (server
// liquidity.thin_only, stamped hard_to_exit.entry_alert) now arrives in monitor.queue.hard_to_exit, never in items: it
// never chimes, is not in the Ideas list or its counts, sits in the folded Hard to exit footer section with the HARD TO
// EXIT chip and still needs a written reason to approve. SIMULATED fixtures, fixed clock.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const DASH = path.join(__dirname, '../web/lib/desk-logic');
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
    queue: {items: [], blocked: [], hard_to_exit: [], held: [], watch: [], ...queue}}});

test('newIdeaIds never chimes a hard-to-exit card (owner 22 Oct ~15:15 reversal); an ordinary idea chimes once', () => {
  const state = {};
  FX.newIdeaIds([], state);   // the first payload primes
  assert.deepEqual(FX.newIdeaIds([thin('H1')], state), [], 'old code (T-1334) chimed the thin-only card');
  assert.deepEqual(FX.newIdeaIds([thin('H1'), card('OK1')], state), ['OK1']);
  assert.deepEqual(FX.newIdeaIds([thin('H1'), card('OK1')], state), [], 'once per card');
});

test('newIdeaIds never chimes a BLOCK row without the server flag, nor a NO_QUOTE card', () => {
  const state = {};
  FX.newIdeaIds([], state);
  const blocked = thin('B1', {hard_to_exit: {code: 'LIQUIDITY_THIN', line: thinLine}});   // THIN + another failure
  assert.deepEqual(FX.newIdeaIds([blocked], state), []);
  const noQuote = thin('N1', {liquidity: {verdict: 'NO_QUOTE', reasons: ['no live quote']}});
  assert.deepEqual(FX.newIdeaIds([noQuote], state), [], 'NO_QUOTE stays deferred, flag or not');
});

test('a hard-to-exit card sits in Take with care (never folded) with the HARD TO EXIT chip, no sound, and needs a written reason (T-1580)', () => {
  const d = M.buildDesk({...src({items: [card('OK3')], hard_to_exit: [thin('H3')]}), soundNote: () => 'top-ranked'}, {now: NOW});
  const row = d.byKey.get('q:H3');
  assert.equal(row.lane, 'hardexit');
  assert.deepEqual(row.chip, {text: 'HARD TO EXIT', tone: 'act'});
  assert.equal(row.approval.mode, 'override');
  assert.match(row.approval.reason, /^Approve needs a reason: hard to exit \(/);
  assert.match(row.approval.reason, /Hard to exit: volume 2 lots below minimum 100.*Write at least 10 characters/);
  assert.equal(row.hardToExit, thinLine);
  assert.equal(row.soundNote, 'hard to exit: skipped, no sound');
  assert.equal(d.byKey.get('q:OK3').lane, 'approve');
  const lane = id => d.lanes.find(l => l.id === id);
  assert.deepEqual(lane('care').rows.map(r => r.key), ['q:H3']);
  assert.deepEqual(lane('decide').rows.map(r => r.key), ['q:OK3'], 'not in Ready to take');
  assert.equal(lane('decide').toDecide, 1, 'not in the to-decide count');
  assert.match(lane('care').title, /^Take with care · newest \d\d:\d\d$/);   // T-2009: a footer section's head says when the newest came
  assert.ok(M.FOLDABLE_LANES.includes('care'), 'T-2009: Take with care folds (folded by default until calibrated)');
  assert.equal(M.dayLine(d, src({}).monitor).decide, 1, 'the day line counts only the Ideas to decide');
});

test('T-2009 lanes: Ready to take, Waiting for entry price, Watch only, then the folded Finished and Take with care (last, folded until calibrated)', () => {
  assert.deepEqual([...M.FOLDABLE_LANES], ['done', 'care']);
  assert.deepEqual([...M.FOLDED_BY_DEFAULT], ['done', 'care']);
  assert.deepEqual(M.LANES.map(l => [l.id, l.title]), [['active', 'My trades'], ['decide', 'Ready to take'],
    ['entry', 'Waiting for entry price'], ['watch', 'Watch only'], ['done', 'Finished'], ['care', 'Take with care']]);
  assert.deepEqual(M.LANES.filter(l => l.footer).map(l => l.id), ['done', 'care']);
});

test('a skipped hard-to-exit card counts as failed a gate, never as alerted', () => {
  const silenced = {by_segment: {FNO: {shown: 3, silenced: 0, by_reason: {}}}};
  const line = M.silencedLine(silenced, 'FNO', {items: [card('OK4')], hard_to_exit: [thin('H4')], blocked: [card('G4', {risk_gate: {verdict: 'BLOCK', checks: []}})], held: []});
  assert.equal(line[0].gateFailed, 2, 'old code counted the thin card as alerted');
  assert.equal(line[0].alerted, 1);
  assert.match(line[0].why, /only failed checks are its thin quote .* skipped: it never sounds/);
});
