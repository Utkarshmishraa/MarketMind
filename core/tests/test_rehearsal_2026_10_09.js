// Demo rehearsal 9 Oct 2026 (docs/designs/screens/2026-10-09-rehearsal): ISSUE fixes on the desk's data / model layer.
// Fixtures are SIMULATED, shaped like the live NIFTY 22200 CE carried leg of the rehearsal.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../web/lib/desk-logic/desk-format.js'));
// T-2507 B2: the open-position plain layer left the Desk with its trades lane (Trades owns open trades)

// TEST view: "Nothing to approve" while the 4.5 MB replay queue loaded; 0 rows on a day without a replay run (FT-07
// kept only today's rows). Now: "Loading test data…", and the latest replay day with its date when today has none.
const M = require(path.join(__dirname, '../web/lib/desk-logic/desk-model.js'));
const REPLAY = (id, at, type = 'NEW_IDEA') => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', title: id, event_at: at, received_at: at,
  message: 'SIMULATED replay', payload: {symbol: 'SIMX', event_type: type, idea_id: `i-${id}`}, risk_gate: {verdict: 'N/A', checks: []}});

test('TEST rows: today\'s replay rows; with none today, the latest replay day with its date', () => {
  const q = {items: [REPLAY('a', '2026-10-07T05:00:00Z'), REPLAY('b', '2026-10-08T05:00:00Z'), REPLAY('c', '2026-10-08T06:00:00Z'), REPLAY('w', '2026-10-08T06:00:00Z', 'WATCH_CE')]};
  const t = F.testQueueRows(q, '2026-10-09');
  assert.equal(t.day, '2026-10-08');
  assert.equal(t.today, false);
  assert.ok(t.items.every(i => i.test && F.istDay(i.received_at) === '2026-10-08'));
  assert.ok(t.items.length >= 2);
  const today = F.testQueueRows({items: [...q.items, REPLAY('d', '2026-10-09T05:00:00Z')]}, '2026-10-09');
  assert.equal(today.day, '2026-10-09');
  assert.equal(today.today, true);
  assert.deepEqual(today.items.map(i => i.event_id), ['d']);
  assert.deepEqual(F.testQueueRows({items: []}, '2026-10-09'), {items: [], watch: [], blocked: [], held: [], day: null, today: false});
});

test('TEST lane: "Loading the Test-a-day run…" while the queue loads, the replay date in the title, never "Nothing to approve" then', () => {
  const NOW = Date.parse('2026-10-09T14:00:00Z');
  const base = {monitor: {version: 'v1', config: {}, active: [], waiting: [], queue: {items: [], blocked: [], held: [], watch: []}, alerts: [], closed_today: {count: 0, items: []}},
    session: {mode: 'CLOSED', label: 'Closed', calendar_verified: true}, limits: {}};
  const lane = (desk) => desk.lanes.find(l => l.id === 'watch');   // T-2111: TEST rows are never Ready to take: Watch only
  const loading = lane(M.buildDesk({...base, testQueue: null}, {now: NOW, test: true, testLoading: true}));
  assert.match(loading.empty, /^Loading the Test-a-day run…/);   // T-1851: TEST shows Test-a-day runs only
  const failed = lane(M.buildDesk({...base, testQueue: null}, {now: NOW, test: true, testError: 'HTTP 503'}));
  assert.match(failed.empty, /^TEST data unavailable: HTTP 503/);
  const tq = F.testQueueRows({items: [REPLAY('b', '2026-10-08T05:00:00Z')]}, '2026-10-09');
  const shown = lane(M.buildDesk({...base, testQueue: tq}, {now: NOW, test: true}));
  assert.match(shown.title, /TEST of Thu 8 Oct \(latest replay; none today\)$/);
  const none = lane(M.buildDesk({...base, testQueue: F.testQueueRows({items: []}, '2026-10-09')}, {now: NOW, test: true}));
  assert.match(none.empty, /^TEST DATA · HISTORICAL REPLAY · no TEST rows in this run at this time\. Move the TEST time\./);   // T-1851 / Part 9: labelled, says what to do; T-2642 Part 8: the one provenance word
  assert.equal(lane(M.buildDesk(base, {now: NOW})).title, 'Being tested on paper', 'live title unchanged');
});
