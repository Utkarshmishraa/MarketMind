// 9 Oct 2026 demo review: a staged idea sends IDEA and later ACTIVATED (both entry rows). Once one is approved, the
// /monitor body marks the other `already_approved`; the desk shows it as APPROVED with no Approve button.
// SIMULATED fixtures only (no market, account or approval evidence).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const contract = {tradingsymbol: 'NIFTY26O1325200CE', option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 25200, instrument_token: 9100, expiry: '2026-10-13'};
const item = (id, type, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(5), message: 'SIMULATED',
  payload: {symbol: 'NIFTY', event_type: type, price: 100, idea_id: 'i-1', contract, detail: {stop: 80, targets: [130, 150]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const monitor = items => ({version: 'v', config: {poll_seconds: 15}, active: [], waiting: [], alerts: [], queue: {items, blocked: [], held: [], watch: []}});

test('an entry row of an idea already approved is not approvable and says why', () => {
  const dup = item('ACT', 'ACTIVATED', {already_approved: {link_id: 'L1', state: 'WAITING_ENTRY', approved_at: iso(20), inbox_event_id: 'IDEA'},
    desk_action: 'WATCH', watch_reason: 'Already approved at 10:10: this is its update, not a second trade'});   // T-2111: the server's reason
  const desk = M.buildDesk({monitor: monitor([dup, item('NEW', 'NEW_IDEA', {desk_action: 'TAKE', payload: {...item('x', 'NEW_IDEA').payload, idea_id: 'i-2'}})])}, {now: NOW});
  const desk2 = desk.lanes.find(l => l.id === 'watch').rows;   // T-1580: an update of an approved idea is Watch only
  const rows = [...desk.lanes.find(l => l.id === 'decide').rows, ...desk2];
  assert.ok(desk2.some(r => r.key === 'q:ACT') && desk.lanes.find(l => l.id === 'decide').rows.some(r => r.key === 'q:NEW'));
  const act = rows.find(r => r.key === 'q:ACT');
  assert.equal(act.approvable, false);
  assert.equal(act.chip.text, 'APPROVED');
  assert.equal(act.approval.reason, 'Watch only — do not trade: Already approved at 10:10: this is its update, not a second trade.');
  assert.notEqual(act.tier, 'decide');
  assert.equal(rows.find(r => r.key === 'q:NEW').approvable, true);   // an unrelated idea is unaffected
});

