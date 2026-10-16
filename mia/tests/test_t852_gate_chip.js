// T-852 (owner 16 Oct: "all the ideas to approve are either blocked or unavailable"): the server ignores non_blocking
// checks for its verdict (risk.yaml idea_gate.non_blocking_checks); the Desk must not relabel a PASS card UNAVAILABLE for
// one of them. A blocking UNAVAILABLE check still does.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../orchestrator/dashboard/desk-format.js'));

test('an informational UNAVAILABLE check keeps a PASS verdict', () => {
  const g = F.gateVerdict({verdict: 'PASS', checks: [{name: 'premium_chase', status: 'PASS'},
    {name: 'historical_expectancy', status: 'UNAVAILABLE', non_blocking: true}, {name: 'risk_reward', status: 'FAIL', non_blocking: true}]});
  assert.equal(g.text, 'PASS');
  assert.equal(g.unavailable, 0);
});

test('a blocking UNAVAILABLE check is still UNAVAILABLE; BLOCK stays BLOCKED', () => {
  assert.equal(F.gateVerdict({verdict: 'PASS', checks: [{name: 'bid_ask_spread', status: 'UNAVAILABLE'}]}).text, 'UNAVAILABLE');
  assert.equal(F.gateVerdict({verdict: 'BLOCK', checks: [{name: 'historical_expectancy', status: 'UNAVAILABLE', non_blocking: true}]}).text, 'BLOCKED');
});
