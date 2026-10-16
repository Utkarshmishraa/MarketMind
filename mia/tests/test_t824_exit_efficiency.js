// T-824: the Session outcomes review shows exit efficiency as RESEARCH, per idea and as a median with n.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const R = require(path.join(__dirname, '../orchestrator/dashboard/desk-review.js'));

test('per idea: percent of the best move kept, after costs, labelled RESEARCH', () => {
  const lines = R.outcomeExitLines({exit_reason: 'stop hit', r_multiple: -1, exit_efficiency: {value: 0.7, net_r: 1.4, best_r: 2}});
  const ee = lines.find(l => l.k === 'Exit efficiency (research)');
  assert.match(ee.v, /^70% of the best \+2\.00 R kept \(net \+1\.40 R after costs\) · RESEARCH$/);
  const never = R.outcomeExitLines({exit_efficiency: {value: null, reason: 'never in favour after entry'}});
  assert.equal(never.find(l => l.k === 'Exit efficiency (research)').v, 'not computable: never in favour after entry');
});

test('summary: a median with n, or the insufficient-sample state with no number', () => {
  const ok = R.counterfactualSummary({exit_efficiency: {median: 0.45, n: 24, state: 'OK'}});
  assert.match(ok.find(l => l.k === 'Exit efficiency (research)').v, /^median 45% of the best move kept · n 24 · RESEARCH$/);
  const few = R.counterfactualSummary({exit_efficiency: {median: null, n: 3, state: 'INSUFFICIENT SAMPLE (3 of 20 closed ideas needed)'}});
  assert.equal(few.find(l => l.k === 'Exit efficiency (research)').v, 'INSUFFICIENT SAMPLE (3 of 20 closed ideas needed) · RESEARCH');
});
