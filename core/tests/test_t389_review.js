// T-389.12 Review view, the first-run tour, the after-close review, lane cap / flood lines, and the T-400 wiring of step 4
// and the status strip (docs/designs/T-389-orchestrator-desk-redesign.md; docs/designs/T-400-risk-and-sizing.md 9.1;
// review M1/M3). SIMULATED fixtures only: never market, account or approval evidence. Pure tests (no DOM).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dash, 'desk-model.js'));
const R = require(path.join(dash, 'desk-rows.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true};
const session = {mode: 'LIVE', calendar_verified: true, closes_in_seconds: 4 * 3600, schedule};
const budget = {one_r: 6000, risk_pct: 2, equity: 300000, equity_as_of: '2026-10-13T09:02:00+05:30', live_cash: 285000, daily_limit_r: 3, max_capital_per_trade_rupees: 12000, max_capital_per_trade_pct: 4, confirmed: true};
const gate = (extra = []) => ({verdict: 'PASS', checks: [{name: 'premium_chase', status: 'PASS', limit: 10, unit: 'percent'}, {name: 'opening_window', status: 'PASS', value: '10:00', limit: '09:30'},
  {name: 'last_entry_time', status: 'PASS', value: '10:00', limit: '14:45'}, ...extra]});
const qItem = (id, minAgo, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: iso(minAgo),
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: {tradingsymbol: `NIFTY26O13${id}CE`, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', expiry: '2026-10-20'},
    detail: {stop: 80, targets: [130]}}, risk_gate: gate(), desk_action: 'TAKE', ...over});   // T-2111: the server's verdict
const riskDay = {daily_budget: 18000, daily_limit_r: 3, one_r: 6000, realised_net: -1410.87, open_risk: 1724.28, used: 3135.15, remaining: 14864.85, used_pct: 17.4,
  unavailable: {}, legs: [{name: 'SIM NIFTY 25100 CE', pnl_at_stop: -1724.28, current_stop: 90}]};
const monitor = (over = {}) => ({config: {quote_stale_seconds: 120}, active: [{key: 'p1', position_id: 'p1', name: 'SIM NIFTY 25100 CE', tradingsymbol: 'NIFTY26O1325100CE', side: 'BUY',
  quantity: 65, lots: 1, lot_size: 65, avg_price: 120, ltp: 110, pnl: -650, stop: 95, current_stop: 95, opened_at: iso(60), quote_age_seconds: 2, alerts: []}],
  waiting: [], queue: {items: [qItem('A', 5), qItem('B', 20), qItem('C', 40)], blocked: [], held: [], watch: []}, alerts: [],
  alerts_policy: {enabled: true, group_window_seconds: 300, queue_visible_max: 7}, alert_stats: {flood: false},
  closed_today: {day: {realised: -1352, unrealised: -650, basis: 'FILLS_FIFO_V1'}, items: []}, ...over});
const src = (over = {}) => ({monitor: monitor(), budget, session, limits: {idea_gate: {mode: 'enforce', min_override_chars: 10}}, riskDay, ...over});

test('cap line: today\'s new ideas past the daily cap fold at the bottom of To approve; no cap, TEST or own trades never fold', () => {
  const s = src();
  const lane = d => { const l = d.lanes.find(x => x.id === 'decide'); return {...l, rows: l.rows.filter(r => r.lane === 'approve')}; };   // T-1401: Decide now
  const none = M.buildDesk(s, {now: NOW});
  assert.equal(lane(none).capped, 0); assert.deepEqual(lane(none).rows.map(r => r.key), ['q:A', 'q:B', 'q:C']);   // T-2009: newest trigger first
  const capped = M.buildDesk(s, {now: NOW, alertCap: 2});
  assert.equal(lane(capped).capped, 1);                                   // the earliest two of today stay; the newest folds
  assert.deepEqual(lane(capped).rows.map(r => r.key), ['q:B', 'q:C']);
  assert.deepEqual(lane(capped).cappedEvents, ['A']);
  const open = M.buildDesk(s, {now: NOW, alertCap: 2, capOpen: true});
  assert.deepEqual(lane(open).rows.map(r => [r.key, Boolean(r.capped)]), [['q:B', false], ['q:C', false], ['q:A', true]]);   // the capped card stays below
  assert.equal(lane(M.buildDesk(s, {now: NOW, alertCap: null})).capped, 0);
  assert.equal(lane(M.buildDesk({...s, testQueue: s.monitor.queue}, {now: NOW, test: true, alertCap: 1})).capped, 0);
  assert.equal(R.buildDesk(s, {now: NOW, alertCap: 1}).lanes.find(l => l.id === 'active').rows.length, 1);   // own trades untouched (Charts rail)
});

test('flood mode: ACTION alerts grouped by type all day; CRITICAL never grouped; alerts on no row are listed', () => {
  const alerts = [0, 20, 40].map(i => ({event_id: `n${i}`, event_at: iso(i), event_type: 'STOP_NEAR', tier: 'action', position_id: 'p1', tradingsymbol: 'NIFTY26O1325100CE'}))
    .concat([{event_id: 'c1', event_at: iso(1), event_type: 'STOP_HIT', tier: 'critical', position_id: 'p1'}, {event_id: 'c2', event_at: iso(2), event_type: 'STOP_HIT', tier: 'critical', position_id: 'p1'},
      {event_id: 'd1', event_at: iso(3), event_type: 'WATCH_LOST', tier: 'action'}]);   // T-890: a live no-row type (DAILY_BUDGET_LOW is retired)
  const calm = M.buildDesk(src({monitor: monitor({alerts})}), {now: NOW});
  assert.equal(calm.flood, null);
  assert.equal(R.buildDesk(src({monitor: monitor({alerts})}), {now: NOW}).byKey.get('pos:p1').alerts.filter(g => g.tier === 'action').length, 3);   // 20 min apart > 300 s window
  const fl = M.buildDesk(src({monitor: monitor({alerts, alert_stats: {flood: true, flood_threshold: 10, window_minutes: 10, current_window: 14}})}), {now: NOW});
  const row = R.buildDesk(src({monitor: monitor({alerts, alert_stats: {flood: true, flood_threshold: 10, window_minutes: 10, current_window: 14}})}), {now: NOW}).byKey.get('pos:p1');
  assert.equal(row.alerts.filter(g => g.tier === 'action').length, 1); assert.equal(row.alerts.find(g => g.tier === 'action').count, 3);
  assert.equal(row.alerts.filter(g => g.tier === 'critical').length, 2);
  assert.deepEqual(fl.flood.groups.map(g => [g.type, g.events, g.rows]), [['STOP_NEAR', 3, 1], ['WATCH_LOST', 1, 0]]);
  // T-2507 B2: a group on your trade selects no Desk row (the trade is on Trades)
  assert.deepEqual(fl.flood.groups.map(g => g.firstKey), [null, null]);
  assert.deepEqual(fl.looseOpen.map(g => g.id), ['d1']);
});

// T-1525: the shared fixture review a Tracker sends on a closed leg (trades/personal_trades.py closed_rule_review);
// the Desk row, its case step and the Review card render these checks and judge no rule themselves.
const TRACKER_REVIEW = {verdict: 'RULES_BROKEN', broken: ['exitStop'], learn: 'Exit past the stop cost ₹312.00 (0.30 trade R): exit with a limit order when the stop is reached.',
  checks: [{id: 'stop', label: 'Stop recorded at entry', status: 'KEPT', detail: 'rule stop 76.60'},
    {id: 'window', label: 'Entry inside 09:15–15:15', status: 'KEPT', detail: 'entry 10:43 (risk.yaml last_new_entry_time_ist: the spot freezes at 15:15)'},
    {id: 'chase', label: 'Fill within the chase limit 10%', status: 'N/A', detail: 'personal trade, no alert linked'},
    {id: 'exitStop', label: 'Exit at or before the stop', status: 'BROKEN', detail: 'exit 71.80 was 4.80 pts past the stop 76.60: ₹312.00 = 0.30 trade R'},
    {id: 'plan', label: 'Exit before the plan time 15:15', status: 'N/A', detail: 'held overnight (NRML: shown, not judged)'},
    {id: 'size', label: 'Size within the lots the cash allowed', status: 'UNAVAILABLE', detail: 'sizing at entry is not stored with a closed leg'}]};

