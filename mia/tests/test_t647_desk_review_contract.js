// T-647: the desk Review card (desk-review.js closedTrackerReview) READS the Tracker's per-leg P&L contract
// (TRACKER_PNL_CONTRACT_V1, trade_tracker/fills_basis.py pnl_contract, passed through by GET /api/orchestrator/personal/closed
// with the aliases of orchestrator/pnl_contract.py closed_aliases). Root cause fixed: the card derived charges as
// gross (record `realised`) − closed-trade net, so a carried leg (earlier-session realised part not in `realised`) got a
// second, wrong charges figure, and without a net it estimated charges from risk_inputs. Fixtures are SIMULATED records
// in the shape the Orchestrator serves (contract keys + aliases), not market data.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const R = require(path.join(process.env.T647_REVIEW_JS || path.join(__dirname, '../web/lib/desk-logic/desk-review.js')));

const line = (rv, key) => (rv.lines.find(item => item.k === key) || {}).v;
const NO_CONTRACT_PY = 'this Trade Tracker build sends no P&L contract (T-620); figure unknown';   // orchestrator/pnl_contract.py

// a carried leg: 10 qty bought 8 Oct at 100, closed 9 Oct at 120. `realised` (today's FIFO part) = 200; the part booked
// on 8 Oct (carry_in.realised_before) = 60, so the contract's gross since entry = 260; charges since entry 30 (both
// sessions' orders) -> net since entry 230. Naive realised − charges would say 170.
const CONTRACT = {
  pnl_contract: 'TRACKER_PNL_CONTRACT_V1', pnl_status: 'CLOSED',
  charges_source: 'MIA_ESTIMATE_COSTS_YAML: config/costs.yaml rates (zerodha.com/charges) on the leg\'s executed order values',
  gross_since_entry: 260, gross_since_entry_basis: 'SINCE_ENTRY_FILLS_FIFO_V1', gross_since_entry_reason: null,
  charges_since_entry: 30, charges_since_entry_basis: 'EXECUTED_ORDERS', charges_since_entry_reason: null,
  net_since_entry: 230, net_since_entry_basis: 'net_since_entry = gross_since_entry - charges_since_entry (closed leg)', net_since_entry_reason: null,
  pnl_today: 200, charges_today: 12, net_today: 188,
};
const REC = {
  id: 't647-carried', tradingsymbol: 'NIFTY26O1325000CE', status: 'CLOSED', side: 'BUY', quantity: 10,
  avg_price: 100, exit_price: 120, realised: 200, opened_at: '2026-10-08T04:00:00Z', closed_at: '2026-10-09T04:00:00Z', carried: true,
  levels: {stop: 90, targets: []}, risk_inputs: {charges: 12, charges_scope: 'TODAY_ONLY'},
  ...CONTRACT,
  // closed_aliases (orchestrator/pnl_contract.py): aliases of the since-entry figures
  gross_pnl: 260, net_pnl: 230, net_pnl_reason: null, charges: 30, charges_reason: null,
  // T-1813: the Tracker's trade R (personal_trades.closed_r): (120 − 100) / (100 − 90) = 2.0 gross; net 230 / (10 × 10 qty) = 2.3
  r_multiple: 2.0, r_gross: 2.0, r_net: 2.3, r_stop: 90, r_stop_source: 'MIA_RULE', r_anchor: 100, risk_per_unit: 10, trade_risk: 100,
};

test('carried closed leg: gross, charges and net are the contract figures, not realised − charges arithmetic', () => {
  const rv = R.closedTrackerReview(REC, {});
  assert.equal(rv.gross, 260, 'gross since entry from the contract (realised alone is only today\'s part)');
  assert.equal(rv.charges, 30, 'charges since entry from the contract, never gross − net');
  assert.equal(rv.net, 230, 'net since entry from the contract');
  assert.notEqual(rv.net, REC.realised - REC.charges_since_entry, 'not the naive realised − charges (170)');
  assert.equal(line(rv, 'Result'), '+₹260.00 gross (your fills, FIFO) − ₹30.00 charges = +₹230.00 net · Tracker P&L contract (TRACKER_PNL_CONTRACT_V1), since entry');
  assert.match(line(rv, 'P&L basis'), /^gross: SINCE_ENTRY_FILLS_FIFO_V1 · charges: MIA_ESTIMATE_COSTS_YAML.* \(EXECUTED_ORDERS\) · net: net_since_entry = gross_since_entry - charges_since_entry/);
  // T-1813: trade R is the Tracker's figure (gross R from the exit price, net R from the contract's net 230), passed through
  assert.equal(rv.tradeR, 2.0);
  assert.equal(rv.rNet, 2.3);
});

test('contract with unknown charges: charges and net UNAVAILABLE with the contract reason; nothing estimated', () => {
  const why = 'fills (order values) unknown for this leg';
  const rec = {...REC, charges_since_entry: null, charges_since_entry_reason: why, net_since_entry: null, net_since_entry_reason: why,
    net_pnl: null, net_pnl_reason: why, charges: null, charges_reason: why, r_net: null};   // T-1813: no net, so the Tracker gives no net R
  const rv = R.closedTrackerReview(rec, {});
  assert.equal(rv.gross, 260);
  assert.equal(rv.charges, null);
  assert.equal(rv.net, null);
  assert.equal(rv.rNet, null);
  assert.equal(line(rv, 'Result'), `+₹260.00 gross (your fills, FIFO) · net UNAVAILABLE: ${why} · Tracker P&L contract (TRACKER_PNL_CONTRACT_V1), since entry`);
});

test('missing contract (older Tracker, as orchestrator/pnl_contract.py passes it): every figure unknown, never derived', () => {
  // the Orchestrator's contract_of(): pnl_contract null, figures null, *_reason = NO_CONTRACT
  const passed = {...REC, pnl_contract: null, gross_since_entry: null, charges_since_entry: null, net_since_entry: null,
    gross_since_entry_reason: NO_CONTRACT_PY, charges_since_entry_reason: NO_CONTRACT_PY, net_since_entry_reason: NO_CONTRACT_PY,
    gross_pnl: null, net_pnl: null, net_pnl_reason: NO_CONTRACT_PY, charges: null, charges_reason: NO_CONTRACT_PY,
    risk_inputs: {charges: 8, realised_gross: 200},
    r_multiple: null, r_gross: null, r_net: null, r_stop: null, r_anchor: null, risk_per_unit: null, trade_risk: null};   // older Tracker: no closed_r (T-1813) either
  const rv = R.closedTrackerReview(passed, {});
  assert.equal(rv.gross, null);
  assert.equal(rv.charges, null);
  assert.equal(rv.net, null);
  assert.equal(rv.tradeR, null);
  assert.equal(line(rv, 'Result'), `UNAVAILABLE: ${NO_CONTRACT_PY} gross (your fills, FIFO) · net UNAVAILABLE: ${NO_CONTRACT_PY} · Tracker P&L contract (missing), since entry`);
  assert.equal(line(rv, 'P&L basis'), undefined);
  // a bare record (no contract keys at all, e.g. an old cached body): same, with the desk's own reason
  const bare = {id: 'old', status: 'CLOSED', side: 'BUY', quantity: 10, avg_price: 100, exit_price: 120, realised: 200, net_pnl: 170,
    levels: {stop: 90}, risk_inputs: {charges: 30}};
  const rb = R.closedTrackerReview(bare, {closedTrade: {net_pnl: 170}});
  assert.equal(rb.net, null, 'neither the closed-trades net nor risk_inputs.charges stands in for the contract');
  assert.equal(rb.charges, null);
  assert.match(line(rb, 'Result'), /^UNAVAILABLE: the Tracker record carries no P&L contract \(T-620\); figure unknown gross/);
});
