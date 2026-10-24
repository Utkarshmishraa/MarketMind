// T-589 (T-551 C: DK3 strip wraps at 1673, 1b post-close data shown as amber STALE): the pure model parts. The layout part
// (one strip row at 1673 in every phase, header row with no overlap) is in tests/e2e/desk-v2-cases.cjs (T-589 block; run by the desk-v2-*-ui.cjs parts).
// SIMULATED fixtures only: never market, account or approval evidence.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(dash, 'desk-model.js'));

const NOW = Date.parse('2026-10-13T11:00:00Z');   // Tue 13 Oct 2026 16:30 IST, after the close (SIMULATED clock)
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const closed = M.phaseOf({mode: 'CLOSED', label: 'Closed', calendar_verified: true, schedule}, null, NOW);
const live = M.phaseOf({mode: 'LIVE', label: 'In session', calendar_verified: true, closes_in_seconds: 3 * 3600, schedule}, null, NOW - 5 * 3600 * 1000);
const ctx = (over = {}) => ({kind: 'NIFTY_MARKET_CONTEXT', as_of: '2026-10-13T09:59:00Z', age_seconds: 3660, stale: true,   // 15:29 IST, the last cycle
  summary: {bias: 'BULLISH', text: 'Trend up'}, integrity: {status: 'PASS', checks: []}, insight: {available: true, as_of: '2026-10-13T09:58:00Z', stale: true}, staged_nifty_ideas: [], notes: [], ...over});
const pos = over => ({key: 'p1', quote_age_seconds: 2800, quote_stale: true, ...over});

test('after the close the NIFTY context age reads "closed · last HH:MM" in the neutral tone, never STALE', () => {
  const c = M.niftyContextCard(ctx(), {now: NOW, receivedAt: NOW, phase: closed});
  assert.equal(c.state, 'closed'); assert.equal(c.tone, '');
  assert.deepEqual([c.age.text, c.age.stale, c.age.closed], ['closed · last 15:29', false, true]);
  const age = c.sections.find(s => s.id === 'age');
  assert.equal(age.tone, ''); assert.match(age.rows[0][1], /^15:29 IST · market closed: the last context of the session \(1 h 1 min ago\)$/);
  assert.equal(age.rows[0][2], '');
  const ins = c.sections.find(s => s.id === 'insight').rows.find(r => r[0] === 'As of');
  assert.deepEqual([ins[1], ins[2]], ['15:28 · market closed', '']);
  // a context from an earlier day names the day
  const old = M.niftyContextCard(ctx({as_of: '2026-10-12T09:59:00Z'}), {now: NOW, receivedAt: NOW, phase: closed});
  assert.equal(old.age.text, 'closed · last 12 Oct 15:29');
});

test('in session the same old context is still STALE in amber; with no context at all it stays a warning after the close', () => {
  const c = M.niftyContextCard(ctx(), {now: NOW - 3600 * 1000, receivedAt: NOW - 3600 * 1000, phase: live});
  assert.equal(c.state, 'stale'); assert.equal(c.tone, 'warn'); assert.equal(c.age.stale, true); assert.equal(c.age.closed, false);
  const none = M.niftyContextCard({available: false, reason: 'NO_CONTEXT_YET'}, {now: NOW, phase: closed});
  assert.equal(none.state, 'none'); assert.equal(none.tone, 'warn');
  assert.equal(M.niftyContextCard(ctx(), {now: NOW, receivedAt: NOW}).state, 'stale', 'no phase given: unchanged (stale)');
});

