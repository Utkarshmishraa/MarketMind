// T-560 (post-session review 9 Oct, F9): Review › Diagnostics shows "observed hit rate (n)" for the signal engine's
// OBSERVE-mode signals, from the bar outcomes recorded after the time exit. SIMULATED fixtures only. Pure tests (no DOM).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const R = require(path.join(__dirname, '../orchestrator/dashboard/desk-review.js'));

const rate = (n, hit, stops, time, mean, note = null) => ({n, hit_1r: hit, stops, time_exits: time, rate: n ? hit / n : null, mean_r_at_1r: mean, note});

test('hit rate is shown with n, its split and the too-few note; the basis says UNPROVEN and no costs', () => {
  const view = {session: '2026-10-09', observed_hit_rate: {basis: '1R before the stop on 1-minute bars; no option premium, no costs. UNPROVEN · observe-only.',
    all_sessions: rate(20, 5, 14, 1, -0.42), session: rate(4, 1, 3, 0, -0.5, 'too few to judge (n=4, needs 20)')},
  signals: [{id: 'a', outcome: {first_event: 'R1'}}, {id: 'b', outcome: null, outcome_reason: 'BARS_UNAVAILABLE'}]};
  const lines = R.observedHitRateLines(view);
  const v = k => (lines.find(l => l.k === k) || {}).v;
  assert.equal(v('Observed hit rate, all sessions'), '25% (n=20: 5 1R first · 14 stop · 1 time exit · mean −0.42 R)');
  assert.equal(v('Observed hit rate, 2026-10-09'), '25% (n=4: 1 1R first · 3 stop · 0 time exit · mean −0.50 R) · too few to judge (n=4, needs 20) · 1 without an outcome yet (bars unavailable)');
  assert.match(v('Basis'), /UNPROVEN/);
  assert.match(v('Basis'), /no costs/);
});

test('no outcomes yet says n=0, and an old build without the field says so instead of a number', () => {
  const lines = R.observedHitRateLines({session: 'd', observed_hit_rate: {basis: 'b', all_sessions: rate(0, 0, 0, 0, null), session: rate(0, 0, 0, 0, null)}, signals: []});
  assert.equal(lines[0].v, 'no outcome recorded yet (n=0)');
  assert.match(R.observedHitRateLines({signals: []})[0].v, /not available/);
});
