// Demo rehearsal 9 Oct 2026 (docs/designs/screens/2026-10-09-rehearsal): ISSUE fixes on the desk's data / model layer.
// Fixtures are SIMULATED, shaped like the live NIFTY 22200 CE carried leg of the rehearsal.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const F = require(path.join(__dirname, '../web/lib/desk-logic/desk-format.js'));

// The desk computed (ltp - avg_price) / (avg_price - rule stop) = −0.43 while the Tracker's risk_now said −0.15 (from
// its anchor entry and the stop recorded at entry). One source: the Tracker's r_multiple_now via /monitor.
const LEG = {side: 'BUY', quantity: 75, lots: 1, lot_size: 75, avg_price: 120, ltp: 93.6, stop: 58.6, current_stop: 58.6,
  targets: [180], pnl: null, pnl_basis: 'KITE_NET_AVERAGE_NO_FILLS', r_multiple_now: -0.15};

test('open position: trade R is the Tracker\'s r_multiple_now, never recomputed from the average and the rule stop', () => {
  const p = F.plainPosition(LEG, {});
  assert.equal(p.cards.find(c => c.label === 'Trade R now').value, '−0.15');
  assert.match(p.sentence, /\(−0\.15 trade R\)/);
  const none = F.plainPosition({...LEG, r_multiple_now: null}, {});
  assert.equal(none.cards.find(c => c.label === 'Trade R now').value, 'UNKNOWN', 'no Tracker figure: UNKNOWN, not a desk guess');
});

test('open P&L UNKNOWN: the price ladder carries no rupee figure either (one basis with the P&L line)', () => {
  const p = F.plainPosition(LEG, {});
  assert.equal(p.cards.find(c => c.label === 'P&L now').value, 'UNKNOWN');
  assert.match(p.sentence, /profit or loss UNKNOWN/);
  assert.ok(p.ladder, 'the ladder still shows the prices');
  assert.ok(p.ladder.every(r => r.rupees === ''), 'no "Now −₹1,979" while the P&L says UNKNOWN');
  const known = F.plainPosition({...LEG, pnl: -1980}, {});
  assert.equal(known.ladder.find(r => r.label === 'Now').rupees, '−₹1,980');
});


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
  assert.match(none.empty, /^No TEST rows in this run at this time\./);   // T-1851: a Test-a-day run with no rows
  assert.equal(lane(M.buildDesk(base, {now: NOW})).title, 'Not takeable now', 'live title unchanged');
});
