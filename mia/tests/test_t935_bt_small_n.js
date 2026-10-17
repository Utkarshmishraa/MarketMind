// T-935 (from T-292 FT-42): desk-format.js btStats printed "n 1 · T1 100%" from a single backtest trade (ideas-view.js
// backtest row and tooltip). Below the minimum sample it now says "too few trades to judge (n=1)" and keeps the count.
// The floor is the stats block's replay_lab baseline (config/validation.yaml reporting.min_n) when the block carries it,
// else the desk's existing FT-42 floor (20). SIMULATED stats blocks; never market evidence.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../orchestrator/dashboard/desk-format.js'));

const block = (n, extra = {}) => ({n, t1_rate: n === 1 ? 1 : 0.55, expectancy_rupees: 420, ...extra});
const baseline = n => ({n, min_n: 30, sufficient: n >= 30});   // replay_lab/baseline.py rate_block shape

test('n=1: "too few trades to judge (n=1)", never "T1 100%"', () => {
  assert.equal(F.btStats(block(1)), 'too few trades to judge (n=1) · ₹420/lot');
  assert.equal(F.btStats(block(1, {baseline: baseline(1)})), 'too few trades to judge (n=1) · ₹420/lot');
  assert.doesNotMatch(F.btStats(block(1)), /100%/);
});

test('at the replay_lab baseline floor (min_n 30): 29 is too few, 30 shows the rate', () => {
  assert.equal(F.btStats(block(29, {baseline: baseline(29)})), 'too few trades to judge (n=29) · ₹420/lot');
  assert.equal(F.btStats(block(30, {baseline: baseline(30)})), 'n 30 · T1 55% · ₹420/lot');
  assert.equal(F.btStats(block(30, {baseline: {min_n: 30}})), 'n 30 · T1 55% · ₹420/lot', 'min_n without sufficient');
  assert.equal(F.btStats(block(29, {baseline: {min_n: 30}})), 'too few trades to judge (n=29) · ₹420/lot');
});

test('a block without a baseline (list summary) uses the desk FT-42 floor of 20', () => {
  assert.equal(F.btStats(block(19)), 'too few trades to judge (n=19) · ₹420/lot');
  assert.equal(F.btStats(block(20)), 'n 20 · T1 55% · ₹420/lot');
});

test('no trades stays "n 0"', () => {
  assert.equal(F.btStats(null), 'n 0');
  assert.equal(F.btStats({n: 0}), 'n 0');
});
