// T-887 (owner 16 Oct 2026: "there should be no such personal rules (this is a market standard application)").
// T-882 removed the personal 1R / daily budget / capital cap on the server. The desk model must not describe any of them
// as live, even when an older server body still carries one_r, a capital cap, the Tracker's old OVER_BUDGET / SKIP_SIZE
// sizing record or a give-back in account R. Facts stay: loss per lot, Kite cash, open risk, a trade's OWN R.
// SIMULATED fixtures only: never market, account or approval evidence. Pure model test (no DOM).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dash, 'desk-model.js'));

const PERSONAL = /\b1R\b|daily (loss )?budget|capital cap|account R|R \(acct\)/i;
const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}, CM_CAS: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
// an OLD server body: the personal 1R, daily budget and capital cap that T-882 removed
const OLD_BUDGET = {one_r: 6000, risk_pct: 2, equity: 300000, live_cash: 285000, daily_limit_r: 3, daily_budget_rupees: 18000,
  max_capital_per_trade_rupees: 12000, max_capital_per_trade_pct: 4, confirmed: true};
const OLD_RISK_DAY = {daily_budget: 18000, daily_limit_r: 3, one_r: 6000, realised_net: -1410.87, open_risk: 1724.28, used: 3135.15,
  remaining: 14864.85, used_pct: 17.4, one_r_available: 6000, unavailable: {}, legs: []};
const contract = sym => ({tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 25200, instrument_token: 9100, display_name: 'NIFTY 13th w OCT 25200 CE', expiry: '2026-10-13'});
const qItem = (id, minAgo, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(minAgo), message: 'SIMULATED',
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: contract(`NIFTY26O13${id}CE`), detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED reason']}},
  risk_gate: {verdict: 'PASS', checks: []},
  sizing: {fit: 'FITS', lots_that_fit: 2, lots_that_fit_by_risk: 3, lots_that_fit_by_cash: 2, lots_that_fit_by_capital: 1, binding: ['cash'], one_r: 6000, one_r_available: 6000,
    capital_cap_rupees: 12000, loss_per_lot_at_stop: 1300, costs_per_lot: 60, slippage_per_lot: 30, loss_per_lot_all_in: 1390, loss_per_lot_all_in_r: 0.23, unavailable: {}, notes: []},
  ...over});
// the Tracker's OLD records: sizing against 1R (SKIP_SIZE), risk.one_r, give-back in account R
const pos = (key, over = {}) => ({key, position_id: key, name: `NIFTY 13th w OCT ${key} CE`, tradingsymbol: `NIFTY26O13${key}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY',
  underlying: 'NIFTY', quantity: 130, lots: 2, lot_size: 65, avg_price: 100, ltp: 110, stop: 20, current_stop: 20, targets: [130], opened_at: iso(30),
  quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD'}, pnl_basis: 'FILLS_FIFO_V1', alerts: [], r_multiple_now: 0.13,
  risk: {rupees_to_stop: 10400, reward_risk_t1: 0.38, one_r: 6000},
  sizing: {budget: 6000, one_lot_risk: 5200, risk_at_stop: 10400, lots_that_fit: 1, flag: 'OVER_BUDGET', text: 'over 1R: 1 lots fit'}, ...over});
const DAY = {realised: -1200, unrealised: 1300, basis: 'FILLS_FIFO_V1', entries_today: 4, peak_realised_net: 5000, peak_realised_net_at: iso(60),
  given_back_from_peak: 4000, given_back_from_peak_r: 0.67, give_back_one_r: 6000, given_back_pct_of_peak: 80, give_back_basis: "today's CLOSED legs only"};
const src = () => ({budget: OLD_BUDGET, riskDay: OLD_RISK_DAY, session: {mode: 'LIVE', label: 'In session', calendar_verified: true, closes_in_seconds: 4 * 3600, schedule},
  limits: {idea_gate: {mode: 'enforce', min_override_chars: 10}, last_entry_time: '15:15'},
  monitor: {version: 'v1', config: {poll_seconds: 15, quote_stale_seconds: 120, closed_linger_seconds: 0},
    active: [pos('25100'), pos('25200', {sizing: {budget: 6000, one_lot_risk: 9780, risk_at_stop: 9780, lots_that_fit: 0, flag: 'SKIP_SIZE', text: 'skip: one lot is above 1R'}})],
    waiting: [], queue: {items: [qItem('A', 5), qItem('B', 15, {_detail: 'loading'})], blocked: [], held: [], watch: []}, alerts: [],
    closed_today: {count: 1, day: DAY, items: [{key: 'x1', name: 'NIFTY 13th w OCT 25000 PE', tradingsymbol: 'NIFTY26O1325000PE', closed_at: iso(7), avg_price: 120, exit_price: 101.5,
      risk: {rupees_to_stop: 7000, one_r: 6000}}]}},
  plan: {session: '2026-10-13', as_of: iso(180), backdrop: {indices: {NIFTY: {spot: 25184}}}, checklist: [], notes: ['SIMULATED plan']},
  closed: {available: true, items: [{id: 'L1', tradingsymbol: 'X1', opened_at: iso(100), opened_at_basis: 'FIRST_FILL', risk: {rupees_to_stop: 7000, one_r: 6000}}]},
  outcomes: {items: []}});

const texts = v => JSON.stringify(v, (k, x) => (typeof x === 'function' ? undefined : x));
const hit = s => { const m = PERSONAL.exec(s); return m ? s.slice(Math.max(0, m.index - 80), m.index + 60) : null; };

test('T-887: no desk step, strip or why-line describes a 1R, daily budget or capital cap, even from an old server body', () => {
  const s = src();
  const desk = M.buildDesk(s, {now: NOW});
  const rows = desk.lanes.flatMap(l => l.rows);
  assert.ok(rows.some(r => r.kind === 'idea') && !rows.some(r => r.kind === 'position'), 'T-2507 B2: no open trade on the Desk');
  for (const row of rows) {
    const steps = M.caseSteps(row, s, {now: NOW});
    for (const st of steps) {
      // the step contract Codex builds on (T-886) is unchanged
      for (const k of ['n', 'id', 'title', 'state']) assert.ok(k in st, `${row.key} step ${st.id} keeps ${k}`);
      assert.equal(hit(texts(st)), null, `${row.key} step ${st.id}`);
    }
    assert.equal(hit(texts(M.whyLine(row))), null, `${row.key} whyLine`);
  }
  assert.equal(hit(texts(M.stripFacts(s, NOW))), null, 'strip');
  assert.equal(hit(texts(M.dayStripFacts(DAY))), null, 'day strip');
  assert.equal(hit(texts(M.GLOSSARY)), null, 'glossary');
});

test('T-887: the level facts carry rupees only, never R against an old 1R', () => {
  const facts = M.levelFacts({entry: 100, stop: 80, targets: [130], lotSize: 65, oneR: 6000, side: 'BUY'});
  assert.deepEqual(facts.map(f => f.r), [null, null]);
  assert.doesNotMatch(facts.map(M.levelText).join(' '), /\bR\b/);
  const sz = M.sizingFacts({entry: 100, stop: 80, lotSize: 65, budget: OLD_BUDGET, server: qItem('A', 5).sizing});
  assert.equal(sz.oneR, null); assert.equal(sz.cap, null); assert.equal(sz.oneRAvailable, null);
});

test('T-887 / T-2507: Room today never takes a limit from an old daily budget', () => {
  const {roomToday} = require(path.join(__dirname, '../web/lib/room-today.js'));
  // T-2509 W: an old body (no room_today) is not known, never a limit or room of its own
  const room = roomToday({...OLD_RISK_DAY, pattern: {facts: {losses_in_a_row: 2}}});
  assert.equal(room.limit, null); assert.equal(room.left, null); assert.equal(room.value, null);
  assert.equal(room.state, 'NOT_SERVED');
  // T-2624: "lost today" is the realised loss on a session day (never the open legs' loss at their stops)
  const none = roomToday({...OLD_RISK_DAY, realised_net: -1411, open_risk: 0,
    room_today: {limit: null, used: 1411, left: null, losses_in_a_row: 2, state: 'NO_LIMIT', blocking: false}}, {session: 'OPEN'});
  assert.equal(none.value, 'No limit set');
  assert.equal(none.change, '₹1,411 lost today · 2 losses in a row');
  assert.equal(hit(texts(none)), null);
});

test('T-2509: the warning-only daily-loss limit (owner 31 Oct 2026) only colours Room today; the Desk is unchanged', () => {
  // the server's room_today (ideas/room_today.py): near the owner's own limit it turns amber, past it red, and nothing
  // else on the Desk moves: the same lanes, rows, actions and steps as with no limit (D-006: advisory, never a gate)
  const {roomToday} = require(path.join(__dirname, '../web/lib/room-today.js'));
  const near = {limit: 5000, used: 4000, left: 1000, losses_in_a_row: 2, warn_at: 3750, state: 'NEAR', blocking: false};
  const over = {...near, used: 6000, left: -1000, state: 'OVER'};
  assert.equal(roomToday({...OLD_RISK_DAY, room_today: near}).tone, 'act');
  assert.equal(roomToday({...OLD_RISK_DAY, room_today: over}).tone, 'crit');
  const shape = s => M.buildDesk(s, {now: NOW}).lanes.map(l => [l.id, l.rows.map(r => [r.key, r.kind, r.action, r.state])]);
  const plain = src();
  const limited = src(); limited.riskDay = {...OLD_RISK_DAY, room_today: over};
  assert.deepEqual(shape(limited), shape(plain));
  for (const row of M.buildDesk(limited, {now: NOW}).lanes.flatMap(l => l.rows)) {
    assert.deepEqual(M.caseSteps(row, limited, {now: NOW}).map(st => [st.id, st.state]),
      M.caseSteps(row, plain, {now: NOW}).map(st => [st.id, st.state]), row.key);
  }
});
