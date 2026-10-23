// T-1120 (owner approved 23 Oct 23:10): the Desk Risk and size step shows the server's one plain line of account facts
// (item.sizing.entry_facts.text from orchestrator/risk_budget.entry_facts) for every entry card, a HELD_BACKTEST card
// included; "unknown: <reason>" only when the server sent no facts. Facts only: no suggested size, no gate (D-006).
// SIMULATED fixtures only: never market, account or approval evidence. Pure model test (no DOM).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(dash, 'desk-model.js'));

const NOW = Date.parse('2026-10-23T05:00:00Z');   // Fri 23 Oct 2026 10:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:30']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true};
const session = {mode: 'LIVE', calendar_verified: true, closes_in_seconds: 5 * 3600, schedule};
const LINE = '1 lot costs ₹10,400 (premium ₹8.00 × lot size 1300) · loss at stop ₹2,600 per lot · your Kite cash ₹83,990 covers 8 lots · charges per lot ₹70.45 · worst case per lot ₹10,417';
const FACTS = {unit: 'lot', lot_size: 1300, one_lot_cost: 10400, loss_at_stop_per_lot: 2600, kite_cash: 83990, lots_cash_covers: 8,
  charges_per_lot: 70.45, worst_case_per_lot: 10417.2, unknown: {}, information_only: true, text: LINE};
const card = (id, status, sizing) => ({event_id: id, status, category: 'OPTION_IDEA', segment: 'FNO', event_at: iso(5),
  payload: {symbol: 'IDFCFIRSTB', event_type: 'IDEA', kind: 'OPTION', price: 8, idea_id: `i-${id}`,
    contract: {tradingsymbol: `IDFCFIRSTB26OCT77${id}PE`, option_type: 'PE', lot_size: 1300, underlying: 'IDFCFIRSTB', expiry: '2026-10-27'},
    detail: {stop: 6, targets: [10]}},
  risk_gate: {verdict: 'PASS', checks: [{name: 'premium_chase', status: 'PASS', limit: 10, unit: 'percent'}, {name: 'last_entry_time', status: 'PASS', value: '10:25', limit: '15:00'}]},
  ...(sizing ? {sizing} : {})});
const src = (items, held = []) => ({session, budget: {live_cash: 83990}, limits: {idea_gate: {mode: 'enforce', min_override_chars: 10}},
  riskDay: {open_risk: 0, unavailable: {}, legs: []},
  monitor: {config: {quote_stale_seconds: 120}, active: [], waiting: [], queue: {items, blocked: [], held, watch: []}, alerts: [],
    alerts_policy: {enabled: true, group_window_seconds: 300, queue_visible_max: 7}, alert_stats: {flood: false}, closed_today: {items: []}}});
const riskStep = (s, key) => M.caseSteps(M.buildDesk(s, {now: NOW}).byKey.get(key), s, {now: NOW}).find(st => st.id === 'risk');
const line = st => st.lines.find(l => l.k === 'Sizing facts');

test('the server facts line is the first Risk and size line, as sent, on a pending and on a held option card', () => {
  const sizing = {fit: 'FITS', lots_that_fit: 8, lots_that_fit_by_cash: 8, binding: ['cash'], text: 'Lots that fit: 8 (by cash 8). Binding: cash.',
    loss_per_lot_at_stop: 2600, costs_per_lot: 70.45, slippage_per_lot: 104, loss_per_lot_all_in: 2774.45, worst_case_per_lot: 10417.2,
    cash_per_lot: 10417.2, one_lot_notional: 10400, unavailable: {}, notes: [], entry_facts: FACTS};
  const s = src([card('A', 'PENDING_APPROVAL', sizing)], [card('H', 'HELD_BACKTEST', sizing)]);
  for (const key of ['q:A', 'q:H']) {
    const st = riskStep(s, key);
    assert.equal(st.lines[0].k, 'Sizing facts', key);
    assert.equal(line(st).v, LINE, key);
    assert.equal(line(st).tone, '', key);
    assert.doesNotMatch(line(st).v, /suggest|you should|take \d|recommend/i);   // facts, never a size to take
  }
});

test('a fact the server could not compute keeps its unknown reason and is flagged', () => {
  const txt = '1 lot costs ₹10,400 (premium ₹8.00 × lot size 1300) · loss at stop ₹2,600 per lot · your Kite cash unknown: Kite session not valid on this machine today · charges per lot ₹70.45 · worst case per lot ₹10,417';
  const s = src([card('A', 'PENDING_APPROVAL', {fit: 'UNAVAILABLE', lots_that_fit: null, unavailable: {cash: 'Kite session not valid on this machine today'},
    entry_facts: {...FACTS, kite_cash: null, lots_cash_covers: null, unknown: {kite_cash: 'Kite session not valid on this machine today'}, text: txt}})]);
  const st = riskStep(s, 'q:A');
  assert.equal(line(st).v, txt);
  assert.equal(line(st).tone, 'act');
});

test('no server sizing block: one "unknown: <reason>" line, never invented figures', () => {
  const s = src([card('A', 'PENDING_APPROVAL', null)]);
  const st = riskStep(s, 'q:A');
  assert.equal(line(st).v, 'unknown: the server sent no sizing facts (its Kite cash read failed)');
  assert.equal(line(st).tone, 'act');
});
