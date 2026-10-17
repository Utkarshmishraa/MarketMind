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

test('the strip phase is short (the full server label is the title), so the strip fits one row in every phase', () => {
  const last = M.phaseOf({mode: 'LIVE', label: 'In session', closes_in_seconds: 25 * 60, schedule}, null, NOW);
  assert.equal(last.id, 'last'); assert.equal(last.short, 'LAST 25 MIN'); assert.match(last.label, /In session · 25 min to close/);
  const auction = M.phaseOf({mode: 'CLOSING', label: 'Closing auction: index frozen, derivatives still trading', closes_in_seconds: 900, schedule}, null, NOW);
  assert.equal(auction.short, 'LAST 15 MIN'); assert.match(auction.label, /Closing auction: index frozen/);
  const quiet = M.phaseOf({mode: 'LIVE', closes_in_seconds: 6 * 3600, schedule}, {quiet_from: '2026-10-13T09:15:00+05:30', quiet_until: '2026-10-13T09:30:00+05:30'}, Date.parse('2026-10-13T03:50:00Z'));
  assert.equal(quiet.id, 'opening'); assert.equal(quiet.short, 'QUIET TO 09:30');
  assert.equal(live.short, 'IN SESSION'); assert.equal(closed.short, 'CLOSED');
  const ui = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(ui, /setText\(phaseEl\.firstChild, \(ph\.short \|\| ph\.label\)/, 'the strip shows the short phase');
  assert.match(ui, /setAttr\(phaseEl, 'title', `\$\{ph\.label\}/, 'the full label stays in the title');
  const css = fs.readFileSync(path.join(dash, 'desk-v2.css'), 'utf8');
  assert.match(css, /@media \(min-width: 1600px\) and \(max-width: 1799px\) \{ \.dv-strip > \.dv-tourslot, \.dv-strip > \.dv-q\.dv-wide \{ display: none; \} \}/);
});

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

test('Kite and Insight strip pills: neutral "closed" after the close, STALE / amber in session, an error stays red', () => {
  const sfClosed = M.stripFacts({monitor: {active: [pos(), pos({key: 'p2'})]}}, NOW, closed);
  assert.equal(sfClosed.anyStale, false); assert.equal(sfClosed.marketClosed, true);
  const sfLive = M.stripFacts({monitor: {active: [pos()]}}, NOW, live);
  assert.equal(sfLive.anyStale, true); assert.equal(sfLive.marketClosed, false);
  assert.equal(M.stripFacts({monitor: {active: [pos({quote_state: 'MARKET_CLOSED'})]}}, NOW, live).anyStale, false, 'the Tracker says the market is closed');
  assert.equal(M.stripFacts({monitor: {active: [pos()]}}, NOW).anyStale, true, 'no phase given: unchanged');
  assert.deepEqual(M.insightPill('STALE', 'warn', closed).text, 'Insight closed');
  assert.equal(M.insightPill('STALE', 'warn', closed).tone, '');
  assert.match(M.insightPill('STALE', 'warn', closed).title, /last Insight check said STALE/);
  assert.deepEqual(M.insightPill('STALE', 'warn', live), {text: 'Insight STALE', tone: 'warn', title: null});
  assert.deepEqual(M.insightPill('ERROR', 'bad', closed), {text: 'Insight ERROR', tone: 'bad', title: null}, 'an error is never hidden');
  assert.deepEqual(M.insightPill('', 'ok', closed), {text: 'Insight OK', tone: 'ok', title: null});
  const ui = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(ui, /sf\.marketClosed \? 'Kite closed'/);
  assert.match(ui, /M\.niftyContextCard\(data\.niftyCtx, \{now, receivedAt: data\.niftyCtxAt, error: data\.niftyCtxError, phase: deskModel\.phase\}\)/);
});
