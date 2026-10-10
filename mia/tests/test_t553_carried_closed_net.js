const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const R = require(path.join(__dirname, '../orchestrator/dashboard/desk-review.js'));

const line = (rv, key) => rv.lines.find(item => item.k === key)?.v;

// T-553, kept under T-647: a carried leg's today-only charges (risk_inputs, TODAY_ONLY) never stand in for its
// since-entry charges. Since T-647 the card reads the T-620 P&L contract on the record (not the closed-trades net).
test('closed review uses the Tracker P&L contract for a carried leg, not today-only charges', () => {
  const rec = {
    id: 'carried-closed', tradingsymbol: 'RELIANCE26OCT1400CE', status: 'CLOSED', side: 'BUY', quantity: 10,
    avg_price: 100, exit_price: 120, realised: 200, opened_at: '2026-10-08T04:00:00Z',
    closed_at: '2026-10-09T04:00:00Z', carried: true,
    levels: {stop: 90, targets: []}, risk_inputs: {charges: 8, charges_scope: 'TODAY_ONLY'},
    pnl_contract: 'TRACKER_PNL_CONTRACT_V1', gross_since_entry: 200, charges_since_entry: 30, net_since_entry: 170,
  };
  const rv = R.closedTrackerReview(rec, {});
  assert.equal(rv.net, 170);
  assert.equal(rv.charges, 30);
  assert.match(line(rv, 'Result'), /₹30\.00 charges = \+₹170\.00 net/);
  assert.match(line(rv, 'Result'), /Tracker P&L contract/);

  const why = 'the charges of the earlier session\'s order are unknown (carried leg)';
  const unavailable = R.closedTrackerReview({...rec, charges_since_entry: null, charges_since_entry_reason: why,
    net_since_entry: null, net_since_entry_reason: why}, {});
  assert.equal(unavailable.net, null);
  assert.equal(unavailable.charges, null, 'today-only charges 8 are never used');
  assert.match(line(unavailable, 'Result'), /net UNAVAILABLE: the charges of the earlier session's order are unknown \(carried leg\)/);
});
