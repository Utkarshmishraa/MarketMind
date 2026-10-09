// T-558 (post-session review 9 Oct, F5): Review › Session outcomes shows the ACTUAL result at the idea's own exit and
// a separate, labelled COUNTERFACTUAL "if booked at T1" line. SIMULATED fixtures only. Pure tests (no DOM).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const R = require(path.join(__dirname, '../orchestrator/dashboard/desk-review.js'));

test('T1 then trailed at cost: actual 0 R with the reason, T1 booking shown as counterfactual', () => {
  const lines = R.outcomeExitLines({outcome: 'T1_BEFORE_STOP', exit_reason: 'trailed at cost after T1', r_multiple: 0,
    net_rupees_1_lot: -62.4, counterfactual_t1_exit_r: 0.73, counterfactual_t1_exit_net_rupees_1_lot: 1405});
  const v = k => (lines.find(l => l.k === k) || {}).v;
  assert.match(v('Exit (actual)'), /^trailed at cost after T1 · 0\.00 R · ₹ −62 after costs$/);
  assert.match(v('If booked at T1 (counterfactual)'), /^\+0\.73 R · ₹ \+1,405 after costs · COUNTERFACTUAL, not what the idea did$/);
});

test('a stop-first row has no counterfactual line; an open T1 row says nothing is booked yet', () => {
  const stop = R.outcomeExitLines({outcome: 'STOP_FIRST', exit_reason: 'stop', r_multiple: -1, counterfactual_t1_exit_r: -1});
  assert.equal(stop.length, 1);
  assert.match(stop[0].v, /^stop · −1\.00 R$/);
  const open = R.outcomeExitLines({outcome: 'T1_BEFORE_STOP', exit_reason: null, r_multiple: null, counterfactual_t1_exit_r: 1});
  assert.match(open[0].v, /still open after T1/);
  assert.match(open[1].k, /counterfactual/);
});

test('summary: actual R sum, the counterfactual total labelled apart, and the trailed-at-cost count', () => {
  const lines = R.counterfactualSummary({realised_r: {sum: -1.0, n: 3}, t1_then_trailed_at_cost: 2,
    counterfactual_t1_exit: {r_sum: 0.46, n: 3, net_rupees_1_lot: 812, rupees_known: 3, label: 'COUNTERFACTUAL: ...'}});
  const v = k => (lines.find(l => l.k === k) || {}).v;
  assert.equal(v('Actual R (sum)'), '−1.00 R over 3 closed');
  assert.match(v('If every T1 had been booked (counterfactual)'), /^\+0\.46 R over 3 · ₹ \+812 1 lot after costs · COUNTERFACTUAL, not part of the totals above$/);
  assert.match(v('T1 then trailed at cost'), /^2 idea\(s\) touched T1 and closed at about entry/);
  assert.equal(R.counterfactualSummary({}).length, 1);
});
