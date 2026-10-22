// T-493: opposite directions from different signal engines on one underlying are flagged CONFLICT on every row involved
// (presentation only: nothing blocked, hidden or re-ranked). Board acceptance: a fixture with opposite-side ideas shows
// CONFLICT. SIMULATED fixtures, fixed clock.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const contract = (sym, type) => ({tradingsymbol: sym, option_type: type, lot_size: 65, underlying: 'NIFTY', strike: 25100, instrument_token: 9100, expiry: '2026-10-27'});
const idea = (id, type, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: `SIM ${id}`, event_at: iso(5),
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: contract(`NIFTY26OCT${id}${type}`, type), detail: {stop: 80, targets: [130]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const src = (items, observed = []) => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: {}, budget: {one_r: 6000},
  monitor: {version: 'v1', config: {}, alerts_policy: {enabled: false}, active: [], waiting: [], queue: {items, blocked: [], held: [], watch: []}, alerts: []},
  observed: {family_status: 'UNPROVEN', signals: observed}});

test('a CE idea and a PE observed signal on NIFTY are both flagged CONFLICT, with both sides named', () => {
  const d = M.buildDesk(src([idea('25100', 'CE')], [{signal_id: 'o1', symbol: 'NIFTY 50', side: 'PE', state: 'RUNNING', triggered_at: iso(3)}]), {now: NOW});
  const q = d.byKey.get('q:25100'), o = d.reviewRows.find(r => r.kind === 'observed');   // T-1348: observed signals are Review › Watching rows
  assert.ok(q.flags.includes('CONFLICT') && o.flags.includes('CONFLICT'));
  assert.equal(q.conflict.underlying, 'NIFTY');
  assert.equal(q.conflict.bullish.length, 1);
  assert.equal(q.conflict.bearish.length, 1);
  const ev = JSON.stringify(M.caseSteps(q, src([idea('25100', 'CE')]), {now: NOW}).find(s => s.id === 'evidence'));
  assert.match(ev, /engines disagree on NIFTY: bullish .* · bearish .* · information only, nothing is blocked/);
});

test('same direction, different underlyings or no readable direction: no CONFLICT', () => {
  const same = M.buildDesk(src([idea('25100', 'CE'), idea('25200', 'CE')], [{signal_id: 'o1', symbol: 'NIFTY', side: 'CE', state: 'RUNNING'}]), {now: NOW});
  assert.ok(same.rows.every(r => !r.flags.includes('CONFLICT')));
  const other = M.buildDesk(src([idea('25100', 'CE')], [{signal_id: 'o1', symbol: 'BANKNIFTY', side: 'PE', state: 'RUNNING'}]), {now: NOW});
  assert.ok(other.rows.every(r => !r.flags.includes('CONFLICT')));
  const unknown = M.buildDesk(src([idea('25100', 'CE')], [{signal_id: 'o1', symbol: 'NIFTY', state: 'RUNNING'}]), {now: NOW});
  assert.ok(unknown.rows.every(r => !r.flags.includes('CONFLICT')), 'no side on the observed signal: never guessed');
});

test('a sold PE is bullish (no conflict with a long CE); a long PE idea against a long CE idea conflicts', () => {
  const sold = idea('S1', 'PE', {category: 'OPTION_SELL_IDEA'});
  const d = M.buildDesk(src([idea('25100', 'CE'), sold]), {now: NOW});
  assert.ok(d.rows.every(r => !r.flags.includes('CONFLICT')), 'short PE + long CE agree (both bullish)');
  const d2 = M.buildDesk(src([idea('25100', 'CE'), idea('25000', 'PE')]), {now: NOW});
  assert.ok(d2.byKey.get('q:25100').flags.includes('CONFLICT') && d2.byKey.get('q:25000').flags.includes('CONFLICT'));
});
