const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const R = require(path.join(__dirname, '../orchestrator/dashboard/desk-review.js'));

const line = (rv, key) => rv.lines.find(item => item.k === key)?.v;

test('closed review uses Tracker closed-trade net for a carried leg, not today-only charges', () => {
  const rec = {
    id: 'carried-closed', tradingsymbol: 'RELIANCE26OCT1400CE', status: 'CLOSED', side: 'BUY', quantity: 10,
    avg_price: 100, exit_price: 120, realised: 200, opened_at: '2026-10-08T04:00:00Z',
    closed_at: '2026-10-09T04:00:00Z', carried: true,
    levels: {stop: 90, targets: []}, risk_inputs: {charges: 8, charges_scope: 'TODAY_ONLY'},
  };
  const rv = R.closedTrackerReview(rec, {closedTrade: {net_pnl: 170, net_pnl_reason: null}});
  assert.equal(rv.net, 170);
  assert.equal(rv.charges, 30);
  assert.match(line(rv, 'Result'), /₹30\.00 charges = \+₹170\.00 net/);
  assert.match(line(rv, 'Result'), /Tracker closed-trades net/);

  const unavailable = R.closedTrackerReview(rec, {});
  assert.equal(unavailable.net, null);
  assert.match(line(unavailable, 'Result'), /since-entry charges are not available for this carried leg/);
});
