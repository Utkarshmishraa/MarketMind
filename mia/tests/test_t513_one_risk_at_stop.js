'use strict';
// T-513 (re-review 9 Oct D-03): one "risk at the stop" per open leg on every page = the Tracker's
// risk_now.risk_at_stop, served per leg by GET /risk-day as -pnl_at_stop. Fixtures are the live 9 Oct 09:18-09:24 IST
// bodies (trimmed): one NIFTY 22200 CE leg, 390 qty at 234.50, initial stop 119, trailed stop 214.30.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));

const trackerItem = {tradingsymbol: 'NIFTY26O1322200CE', quantity: 390,
  risk: {rupees_to_stop: 3155.75, reward_risk_t1: 0.77, one_r: 1628.69},                 // first fill, entry stop: stale
  risk_now: {stop: 214.3, stop_source: 'MIA_RULE', risk_at_stop: 8563.48, risk_at_stop_r: 5.26, r_multiple_now: 1.13},
  sizing: {budget: 1628.69, risk_at_stop: 45045.0, one_lot_risk: 7507.5, lots_that_fit: 0, flag: 'SKIP_SIZE'}};
const monitorRow = {name: 'NIFTY 13th w OCT 22200 CE', tradingsymbol: 'NIFTY26O1322200CE', display_name: 'NIFTY 13th w OCT 22200 CE',
  quantity: 390, avg_price: 234.5, stop: 119, current_stop: 214.3, side: 'BUY', closing: false,
  opened_at: '2026-10-08T09:45:30Z', opened_at_basis: 'FIRST_FILL',
  sizing: {budget: 1628.69, risk_at_stop: 45045.0, one_lot_risk: 7507.5, lots_that_fit: 0, flag: 'SKIP_SIZE'}};
const riskDay = {one_r: 1628.69, daily_budget: 4886.07, used: 8563.48, used_pct: 175.3, open_risk: 8563.48, realised_net: 0,
  legs: [{name: 'NIFTY 13th w OCT 22200 CE', pnl_at_stop: -8563.48, current_stop: 214.3}], unavailable: {}};

test('T-513: the Tracker item and the /monitor row give the same risk at the stop (risk_now = risk-day leg)', () => {
  assert.equal(M.riskAtStopNow(trackerItem, null), 8563.48);
  assert.equal(M.riskAtStopNow(monitorRow, riskDay), 8563.48);
  assert.equal(M.riskAtStopNow(monitorRow, null), null);                     // unknown, never the stale 3,155.75
  assert.equal(M.riskAtStopNow({...trackerItem, risk_now: {risk_at_stop: -120}}, null), 0);   // locked profit is not risk
});

test('T-513: the 1-lot entry-size figure is labelled as the entry stop, before charges', () => {
  const t = M.heldSizing(monitorRow, {one_r: 1628.69});
  assert.match(t, /1 lot = 4\.61 R at the entry stop, before charges, above your 1R/);
});

test('T-513: the "above 1R" rule counts an open leg by the risk at the current stop and says which figure it used', () => {
  const src = {monitor: {active: [{...monitorRow, sizing: null}], closed_today: {day: {trades: 0, entries_today: 1}}},
    closed: {items: []}, budget: {one_r: 1628.69}, limits: {last_entry_time: '14:45'}, riskDay};
  const policy = {new_idea_sound: {summary_from_ist: '15:45', valid: true}, ranking: {available: false, reason: 'test'}};
  const s = M.dailySummary(src, policy, Date.parse('2026-10-09T16:00:00+05:30'), null);
  assert.equal(s.rules.above1R.n, 1);   // 8,563.48 > 1R 1,628.69 (old code: 0, it only looked at the sizing flag)
  assert.match(s.rules.above1R.text, /open legs by the risk at the current stop incl\. charges \(GET \/risk-day\)/);
  assert.match(s.rules.above1R.text, /closed legs by the first fill's risk at the entry stop/);
  const unknown = M.dailySummary({...src, riskDay: null}, policy, Date.parse('2026-10-09T16:00:00+05:30'), null);
  assert.equal(unknown.rules.above1R.n, 0);
  assert.match(unknown.rules.above1R.text, /1 open leg\(s\) with the risk at the stop UNKNOWN/);
});
