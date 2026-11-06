// T-1574 (owner 24 Oct 2026: the Desk moves into the web app, staged): the pure pieces both Desks now share, moved out of
// desk-v2.js into desk-model.js / desk-view.js (the React Desk in core/web/components/desk imports them). Run on the old
// Desk's SIMULATED HTTP fixture (tests/e2e/desk-fixture.cjs) with its fixed clock T0; never market or account data.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test, before, after} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dash, 'desk-model.js'));
const V = require(path.join(dash, 'desk-view.js'));
const {SOURCES} = require(path.join(dash, 'desk-sources.js'));   // T-2524: the Desk's read table
const {createServer, T0} = require(path.join(__dirname, '../../tests/e2e/desk-fixture.cjs'));

let fx, src, desk;
before(async () => {
  fx = createServer();
  await new Promise(r => fx.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${fx.server.address().port}`;
  const get = async u => (await fetch(base + u)).json();
  const reads = {};
  for (const [name, s] of Object.entries(SOURCES)) if (!['testQueue', 'outcomes'].includes(name)) reads[name] = await get(s.url);
  const cfg = reads.config;
  src = M.srcBundle({...reads, ideas: reads.ideas.items, history: M.decidedEntriesToday(reads.history.items, T0),
    limits: {...cfg.risk_limits, backtest_gate: cfg.backtest_gate || null}, alertHistory: reads.alertHistory.items});
  desk = M.buildDesk(src, {now: T0, isAcked: () => false, isSnoozed: () => false});
});
after(() => fx.server.close());

test('srcBundle: one bundle shape, null for a source not read yet', () => {
  const b = M.srcBundle({monitor: {a: 1}});
  assert.deepEqual(b.monitor, {a: 1});
  assert.equal(b.ideas, null);
  assert.deepEqual(b.limits, {});
  assert.ok(b.seen instanceof Map);
});

test('withCaseDetail merges only the evidence keys of GET /inbox/{id}; list fields stay the /monitor row\'s', () => {
  const row = desk.byKey.get('q:25100');
  assert.ok(M.caseDetailNeeded(row, 'desk'));
  assert.equal(M.caseDetailNeeded(row, undefined), false, 'a full /monitor body (replay) needs no detail read');
  assert.equal(M.withCaseDetail(row, null, 'desk').src._detail, 'loading');
  assert.equal(M.withCaseDetail(row, {state: 'error', reason: 'HTTP 503'}, 'desk').src._detail_reason, 'HTTP 503');
  const merged = M.withCaseDetail(row, {state: 'ok', body: {sizing: {x: 1}, status: 'REJECTED', message: 'm'}}, 'desk').src;
  assert.equal(merged._detail, 'ok');
  assert.deepEqual(merged.sizing, {x: 1});
  assert.equal(merged.status, row.src.status, 'the list field is not overwritten by the detail');
});

test('deskKpiFacts (T-2507): Ready, Being tested on paper, Alerts today, Favoured side (the page adds Room today), with their age and reason', () => {
  const k = M.deskKpiFacts(desk, {monitor: src.monitor, riskDay: src.riskDay, watch: src.watch, at: {monitor: T0, riskDay: T0, watch: T0}, err: {}}, T0);
  assert.deepEqual(k.map(x => [x.id, x.label]), [['decide', 'Ready - verified'], ['watch', 'Being tested on paper'], ['alerts', 'Alerts today'], ['nifty', 'Favoured side']]);
  assert.ok(!k.some(x => ['open', 'losses', 'daynet'].includes(x.id)), 'open trades, losses in a row and the day net are Trades facts');
  const down = M.deskKpiFacts(desk, {monitorError: 'HTTP 503', at: {}, err: {riskDay: 'x'}}, T0);
  assert.match(down[0].reason, /ideas service not answering \(HTTP 503\)/);
});

test('focusTarget: latest = the newest CRITICAL; an alert id opens the row that carries it', () => {
  assert.equal(M.focusTarget(desk, 'latest', () => false).key, 'pos:p3');
  assert.equal(M.focusTarget(desk, 'al-crit', () => false).key, 'pos:p3');
  assert.equal(M.focusTarget({critical: [], rows: []}, 'latest'), null);
  // T-3092: an asked-for alert not on the list is marked, so the Desk never leaves for Trades on another alert's behalf
  assert.equal(M.focusTarget(desk, 'no-such-alert', () => false).fallback, true);
  assert.equal(M.focusTarget(desk, 'latest', () => false).fallback, undefined);
  assert.equal(M.focusTarget(desk, 'al-crit', () => false).fallback, undefined);
});

test('rowView: at most two chips, the row\'s status chip always among them; line 3 is the held numbers first', () => {
  const v = M.rowView({kind: 'pick', name: 'SIM', flags: ['Price ran past entry', 'INDEX FROZEN'], chip: {text: 'BLOCKED', tone: 'crit'}});
  assert.deepEqual(v.chips.map(c => [c.text, c.tone]), [['Price ran past entry', 'act'], ['BLOCKED', 'crit']]);
  assert.equal(M.rowView({kind: 'pick', name: 'SIM', holdLine: 'H', lvl: 'L'}).line3, 'L');   // T-1580: levels first, the hold line only without levels
  assert.equal(M.rowView({kind: 'pick', name: 'SIM', tier: 'critical'}).glyph, 'critical');
});

test('watchLaneView (T-2111): Watch only shows its first 3 at every desktop width, all when opened or on a phone', () => {
  const rows = [1, 2, 3, 4, 5].map(i => ({name: `NIFTY ${i}`, dist: `${i}%`}));
  assert.equal(M.watchLaneView(rows, {bp: '1366'}).shown, 3);
  assert.equal(M.watchLaneView(rows, {bp: '1920'}).shown, 3);
  assert.equal(M.watchLaneView(rows, {bp: '1366', all: true}).shown, 5);
  assert.equal(M.watchLaneView(rows, {phone: true}).shown, 5);
  assert.equal(M.watchLaneView(rows, {bp: '1366'}).head, 'all (5) ▸', 'newest first: no "nearest" claim');
  assert.equal(M.watchLaneView(rows, {bp: '1366', all: true}).head, 'fewer ▴');
  assert.equal(M.watchLaneView(rows.slice(0, 2), {}).hidden, true);
  assert.equal(M.watchLaneView([], {}).hidden, true);
});

test('caseEvents: this row\'s alert groups newest first, in words', () => {
  // T-2507 B2: the fixture's stop alert is on your trade (Trades now); an idea row's own groups read the same way
  const row = {kind: 'idea', alerts: [{id: 'g1', tier: 'critical', count: 1, latest: {event_type: 'STOP_HIT', event_at: new Date(T0).toISOString(), price: 89.5}},
    {id: 'g2', tier: 'action', count: 2, latest: {event_type: 'STOP_NEAR', event_at: new Date(T0 - 60000).toISOString(), price: 92}}]};
  const ev = M.caseEvents(row, () => false);
  assert.deepEqual(ev.map(e => e.text), ['stop hit at 89.50', 'stop near ×2 at 92.00']);
  assert.equal(M.caseEvents(row, () => true)[0].tier, 'acked');
  assert.equal(desk.byKey.has('pos:p3'), false, 'no trade row on the Desk');
});

test('levelsCardOf / caseHead: the full ladder, the act-now facts and the ranked warnings of the case header', () => {
  const row = desk.byKey.get('q:25150');
  const steps = M.caseSteps(row, src, {now: T0, isAcked: () => false, isSnoozed: () => false, readOnly: false});
  const T = V.ticketOf(row, steps, src, T0);
  const L = V.levelsCardOf(T);
  assert.deepEqual(L.rows.map(r => [r.key, r.value]), [['entry', '100.00'], ['stop', '80.00'], ['T1', '130.00'], ['T2', '150.00'], ['now', T.now.value]]);   // T-2507: the price now joins the Trade levels card
  assert.equal(L.label, 'option premium in ₹, per lot where known');
  const h = V.caseHead(row, steps, T, src, {now: T0});
  assert.deepEqual(h.cells.map(c => c.field), ['stop', 'dist']);   // T-2507: the header keeps the stop and "to stop" only
  assert.match(h.cells.find(c => c.field === 'dist').value, /above the stop$/);
  assert.equal(V.WARN_RANK('PAST SL'), 0);
  assert.ok(V.WARN_RANK('HARD TO EXIT') < V.WARN_RANK('HELD'));
  assert.equal(V.levelsCardOf({entry: {label: 'ENTRY ≥', value: 'UNKNOWN'}, ladder: {}}), null, 'no level at all: no card');
  const appr = V.levelsCardOf({entry: {label: 'TRIGGER', value: '1,840.00', sub: 'SBILIFE below · entry not set yet'}, stop: {label: 'STOP', value: 'not set yet', sub: 'set with the entry'}, now: {label: 'NOW', value: '1,850.50', sub: ''}, ladder: {}});
  assert.deepEqual(appr.rows.map(r => r.key), ['entry', 'stop', 'now'], 'T-2507: an approaching idea lists its trigger (the header no longer does)');
  assert.deepEqual(V.CARD_ORDER.slice(0, 3), ['decision', 'size', 'levels']);
});
