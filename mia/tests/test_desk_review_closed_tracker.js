// Review › Your closed trades from the Tracker closed-leg record (live 8 Oct 2026: the NIFTY 13 OCT 22550 PE leg 2 card
// said UNAVAILABLE for fields the record carries). Fixture = the Tracker record of that leg (fields as served by
// GET /api/tracker/personal/positions?status=all, trimmed); the 1-minute candles are SIMULATED shapes, not market data.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const R = require(path.join(__dirname, '../orchestrator/dashboard/desk-review.js'));

const REC = {
  id: '6403088057399cfd', tradingsymbol: 'NIFTY26O1322550PE', exchange: 'NFO', name: 'NIFTY 13th w OCT 22550 PE', display_name: 'NIFTY 13th w OCT 22550 PE',
  instrument_token: 11421442, kind: 'OPTION', underlying: 'NIFTY', expiry: '2026-10-13', strike: 22550.0, option_type: 'PE', product: 'NRML', side: 'BUY',
  quantity: 260, lots: 1, lot_size: 65, leg_no: 2, max_quantity: 260, avg_price: 189.9, entry_price: 189.9, anchor_entry: 192.0, realised: 18934.5,
  opened_at: '2026-10-08T05:13:10+00:00', opened_at_basis: 'FIRST_FILL', status: 'CLOSED', closed_at: '2026-10-08T05:59:47+00:00',
  exit_price: 262.725, exit_price_basis: 'FILLS_AVERAGE_EXIT',
  levels: {status: 'AVAILABLE', stop: 139.0, targets: [230.0, 270.0, 310.0], trailing_stop: 217.2, current_stop: 217.2},
  risk: {rupees_to_stop: 3445.0, reward_risk_t1: 0.72, one_r: 2005.17},
  events: [
    {type: 'PERSONAL_OPENED', at: '2026-10-08T05:13:14.604954+00:00', price: 192.25},
    {type: 'POSITION_ADDED', at: '2026-10-08T05:13:59.119888+00:00', price: 187.63333333333335},
    {type: 'POSITION_ADDED', at: '2026-10-08T05:15:02.064658+00:00', price: 189.3625},
    {type: 'POSITION_ADDED', at: '2026-10-08T05:20:40.419427+00:00', price: 180.60989999999998},
    {type: 'TARGET_1_HIT', at: '2026-10-08T05:55:58.769406+00:00', price: 256.95},
    {type: 'TRAIL_MOVED', at: '2026-10-08T05:55:58.769406+00:00', price: 256.95},
    {type: 'TARGET_2_HIT', at: '2026-10-08T05:59:14.686654+00:00', price: 276.8},
    {type: 'PERSONAL_CLOSED', at: '2026-10-08T05:59:56.831886+00:00', price: 262.725}],
  user_plan: null,
  risk_inputs: {status: 'CLOSED', side: 'BUY', kind: 'OPTION', realised_gross: 18934.5, charges: 295.02},
  fills: null, fill_count: null,
  // T-647: the T-620 per-leg P&L contract as /personal/closed passes it (same leg figures: gross 18934.50, charges 295.02)
  pnl_contract: 'TRACKER_PNL_CONTRACT_V1', pnl_status: 'CLOSED', charges_source: 'MIA_ESTIMATE_COSTS_YAML',
  gross_since_entry: 18934.5, gross_since_entry_basis: 'SINCE_ENTRY_FILLS_FIFO_V1', gross_since_entry_reason: null,
  charges_since_entry: 295.02, charges_since_entry_basis: 'EXECUTED_ORDERS', charges_since_entry_reason: null,
  net_since_entry: 18639.48, net_since_entry_basis: 'net_since_entry = gross_since_entry - charges_since_entry (closed leg)', net_since_entry_reason: null,
};
const PLAN = {last_exit_ist: '15:15', enabled: true, source: 'config/early_exit.yaml time_stop.last_exit_ist', reason: null};
const ist = hm => Date.parse(`2026-10-08T${hm}:00+05:30`) / 1000;
// SIMULATED 1-minute candles 10:43-12:05 IST: worst low 175.55 at 10:52, best high 285.00 at 11:27 inside the trade;
// after the exit high 280.00 at 11:40, low 250.00 at 11:50, last close (11:59 bar) 255.00
function candles() {
  const out = [];
  for (let t = ist('10:43'); t <= ist('12:05'); t += 60) {
    const after = t > ist('11:29');
    out.push({time: t, open: after ? 256 : 200, high: after ? 260 : 201, low: after ? 255 : 199, close: after ? 256 : 200});
  }
  const at = hm => out.find(b => b.time === ist(hm));
  at('10:52').low = 175.55; at('11:27').high = 285; at('11:40').high = 280; at('11:50').low = 250; at('11:59').close = 255;
  return out;
}
const line = (rv, k) => (rv.lines.find(l => l.k === k || l.k.startsWith(k)) || {}).v;
const RULES = {lastEntry: '15:15', chase: 10};   // T-874: no opening window; the last entry is the sourced 15:15

test('contract name is NSE/Kite style with the cycle; the tradingsymbol stays available for copying', () => {
  assert.equal(R.contractName(REC), 'NIFTY 13 OCT 22550 PE (weekly)');
  assert.equal(R.contractName({tradingsymbol: 'NIFTY26OCT22550PE', underlying: 'NIFTY', expiry: '2026-10-27', strike: 22550, option_type: 'PE'}), 'NIFTY 27 OCT 22550 PE (monthly)');
  assert.equal(R.contractName({display_name: 'NIFTY 13th w OCT 22550 PE'}), 'NIFTY 13 OCT 22550 PE (weekly)');
  const rv = R.closedTrackerReview(REC, {plan: PLAN, candles: candles(), rules: RULES});
  assert.equal(rv.name, 'NIFTY 13 OCT 22550 PE (weekly)');
  assert.equal(rv.tradingsymbol, 'NIFTY26O1322550PE');
  assert.equal(line(rv, 'Contract'), 'NIFTY 13 OCT 22550 PE (weekly) · BUY 260 qty = 4 lots of 65 · tradingsymbol NIFTY26O1322550PE');
  assert.ok(!rv.lines.some(l => /13th w/.test(l.v)));
});

test('every row filled from the record: R and net exact, formula stated, no UNAVAILABLE', () => {
  const rv = R.closedTrackerReview(REC, {plan: PLAN, candles: candles(), rules: RULES});
  assert.ok(!rv.lines.some(l => /UNAVAILABLE/.test(l.v)), rv.lines.filter(l => /UNAVAILABLE/.test(l.v)).map(l => `${l.k}: ${l.v}`).join('\n'));
  assert.equal(rv.net, 18639.48);
  assert.equal(rv.tradeR, 18934.5 / (53 * 260));
  assert.equal(rv.rNet, 18639.48 / (53 * 260));
  assert.equal(line(rv, 'Result'), '+₹18,934.50 gross (your fills, FIFO) − ₹295.02 charges = +₹18,639.48 net · Tracker P&L contract (TRACKER_PNL_CONTRACT_V1), since entry');
  const tr = line(rv, 'Trade R');
  assert.match(tr, /^R-multiple \+1\.37 gross · \+1\.35 net\. Formula \(T-400 5\.5\): risk per unit = first entry 192\.00 − stop at entry 139\.00 = 53\.00; trade risk = 53\.00 × 260 qty = ₹13,780\.00/);
  assert.match(tr, /With 3 adds \(average entry 189\.90\), the risk per unit stays measured from the first entry/);
  assert.doesNotMatch(tr, /1R|budget unit/);   // T-887: the record's old risk.one_r is ignored (no personal 1R)
  assert.equal(line(rv, 'Stop set at entry'), '139.00 · MIA rule stop at entry, not your own stop — you set none in MarketMind');
  assert.match(line(rv, 'Entries'), /^first entry 192\.00 at 10:43 \(first fill\) · add 187\.63 at 10:43 \(R-multiple −0\.08 at the add\) · add 189\.36 at 10:45 \(R-multiple −0\.05 at the add\) · add 180\.61 at 10:50 \(R-multiple −0\.21 at the add\) · average 189\.90 · 3 of 3 adds below the first entry \(averaging down\)$/);
  assert.equal(line(rv, 'Exit'), '262.73 at 11:29 (average of your exit fills) · after target 2 (270.00) hit at 11:29 (traded 276.80); earlier target 1 (230.00) hit at 11:25 (traded 256.95)');
  assert.equal(line(rv, 'Exit at the stop'), 'no · exit 262.73 above the MIA trailing stop 217.20 (139.00 at entry) in force at the exit');
  assert.equal(line(rv, 'Exit before the plan exit 15:15'), 'yes · 11:29 (config/early_exit.yaml time_stop.last_exit_ist)');
  assert.equal(line(rv, 'Entry before 15:15'), 'yes · 10:43 (risk gate last_entry_time: the spot freezes at the continuous close)');
  assert.equal(line(rv, 'MAE / MFE'), 'worst 175.55 at 10:52 (−14.35 pts vs your average 189.90 = −0.27 R-multiple) · best 285.00 at 11:27 (+95.10 pts = +1.79 R-multiple) · from 1-minute candles (high/low), approximate; the first and last minute include prices just before your entry and after your exit');
  assert.equal(line(rv, 'After your exit'), 'next 30 min (11:30–12:00): high 280.00 at 11:40, low 250.00 at 11:50, last close 255.00 · best price vs your exit 262.73: +17.28 pts (+₹4,491.50 at 260 qty) · from 1-minute candles (high/low), approximate');
  assert.equal(line(rv, 'Chase limit'), 'N/A: personal trade, no MIA entry to compare');
  assert.deepEqual(rv.broken, []);
  assert.deepEqual(rv.unchecked, []);
  assert.deepEqual(rv.badge, {text: 'RULES KEPT', tone: 'info'});
});

test('UNAVAILABLE only for fields really missing, each with its specific reason', () => {
  const bare = {...REC, levels: {status: 'UNAVAILABLE'}, risk_inputs: {status: 'CLOSED', charges: null, charges_reason: 'fills (order values) unknown for this leg'},
    charges_since_entry: null, charges_since_entry_reason: 'fills (order values) unknown for this leg', net_since_entry: null, net_since_entry_reason: 'fills (order values) unknown for this leg'};
  const rv = R.closedTrackerReview(bare, {plan: {last_exit_ist: null, reason: 'config/early_exit.yaml time_stop.last_exit_ist not readable (EarlyExitConfigError)'},
    candles: null, candlesReason: '1-minute candles could not be read: the chart route answered HTTP 503: Kite credentials unavailable; contract discovery cannot be fabricated'});
  assert.match(line(rv, 'Result'), /^\+₹18,934\.50 gross \(your fills, FIFO\) · net UNAVAILABLE: fills \(order values\) unknown for this leg · Tracker P&L contract \(TRACKER_PNL_CONTRACT_V1\), since entry$/);
  assert.equal(line(rv, 'Trade R'), 'trade R UNAVAILABLE: the Tracker record carries no stop at entry (levels.stop) and you set none');
  assert.equal(line(rv, 'Stop set at entry'), 'UNAVAILABLE: the Tracker record carries no stop (MIA levels unavailable) and you set none');
  assert.equal(line(rv, 'MAE / MFE'), 'UNAVAILABLE: 1-minute candles could not be read: the chart route answered HTTP 503: Kite credentials unavailable; contract discovery cannot be fabricated');
  assert.equal(line(rv, 'After your exit'), line(rv, 'MAE / MFE'));
  assert.equal(line(rv, 'Exit before the plan exit'), 'UNAVAILABLE: config/early_exit.yaml time_stop.last_exit_ist not readable (EarlyExitConfigError)');
  assert.equal(line(rv, 'Entry before the last-entry time'), "UNAVAILABLE: entry 10:43; the last-entry limit is not in today's risk-gate checks");
  assert.equal(line(rv, 'Exit at the stop'), 'UNAVAILABLE: no stop in the Tracker record and you set none');
  assert.match(line(rv, 'Exit'), /after target 2 hit at 11:29/);   // events are still read
  // candles that do not reach back to the entry say so, with the span returned
  const late = candles().filter(b => b.time >= ist('11:00'));
  const rv2 = R.closedTrackerReview(REC, {plan: PLAN, candles: late, rules: RULES});
  assert.equal(line(rv2, 'MAE / MFE'), 'UNAVAILABLE: the 1-minute candles returned (8 Oct 11:00 to 8 Oct 12:05) do not cover the trade 10:43–11:29');
  // shortly after the close: only part of the 30 minutes exists yet
  const soon = candles().filter(b => b.time <= ist('11:39'));
  assert.match(line(R.closedTrackerReview(REC, {plan: PLAN, candles: soon}), 'After your exit'), /^next 10 min \(11:30–11:40\).*; only 10 of 30 min so far$/);
});

test('your own stop, when set, is the R basis and is named as yours', () => {
  const own = {...REC, user_plan: {stop: 150, initial_stop: 150, set_at: '2026-10-08T05:14:00+00:00', initial_set_at: '2026-10-08T05:14:00+00:00', entry_at_set: 192.0}};
  const rv = R.closedTrackerReview(own, {plan: PLAN, candles: candles(), rules: RULES});
  assert.equal(line(rv, 'Stop set at entry'), '150.00 · your own stop, set 10:44 in MarketMind; MIA rule stop at entry 139.00');
  assert.equal(rv.tradeR, 18934.5 / (42 * 260));
});
