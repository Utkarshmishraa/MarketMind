// T-1564 conditional Desk reads and T-1563 held-card family join: fake timers, a fake ETag server, SIMULATED payloads
// (never market evidence). Old code: the poller sent no If-None-Match (cache 'no-store' only), so the 304 test fails;
// desk-model had no joinBacktestFamilies, so a held card of the new body lost its family's backtest values.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const {create} = require(path.join(dash, 'desk-poll.js'));
require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));

const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
// a server whose body changes only on write(); it answers 304 to an If-None-Match naming the current tag
function server() {
  let version = 1, now = 0, seq = 0;
  const timers = new Map(), sent = [];
  const body = () => ({version, as_of: '2026-10-23T11:00:00+05:30',
    items: [{event_id: 'e1', quote_display: {state: 'LIVE', ltp: 100, as_of: '2026-10-23T05:29:00.000Z'}}]});
  const fetch = async (url, init) => {
    const inm = init && init.headers ? init.headers['If-None-Match'] : undefined;
    sent.push({url, inm, cache: init && init.cache});
    const tag = `"inbox-v${version}"`;
    if (inm === tag) return {ok: false, status: 304, headers: {get: k => (k.toLowerCase() === 'etag' ? tag : null)}, json: async () => { throw new Error('no body on 304'); }};
    const b = body();
    return {ok: true, status: 200, headers: {get: k => (k.toLowerCase() === 'etag' ? tag : null)}, json: async () => b};
  };
  const env = {document: {hidden: false, addEventListener() {}}, fetch,
    setTimeout: (fn, ms) => { const id = ++seq; timers.set(id, {fn, at: now + ms}); return id; }, clearTimeout: id => timers.delete(id)};
  async function advance(ms) {
    const end = now + ms;
    for (;;) {
      await flush();
      const due = [...timers.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) break;
      now = due[1].at; timers.delete(due[0]); due[1].fn();
    }
    now = end; await flush();
  }
  return {poll: create(env), sent, advance, write: () => { version += 1; }};
}

test('the poller sends the last ETag and a 304 hands subscribers the same body again', async () => {
  const s = server();
  const got = [];
  s.poll.subscribe('/api/orchestrator/inbox?mode=live&limit=200', 60000, d => got.push(d));
  await s.advance(0);
  assert.equal(s.sent[0].inm, undefined, 'the first read has no validator');
  assert.equal(s.sent[0].cache, 'no-store', 'the browser cache stays out of it');
  await s.advance(60000);
  assert.equal(s.sent[1].inm, '"inbox-v1"', 'the repeat names the last ETag');
  assert.equal(got.length, 2, 'a 304 is a successful load (no error, no gap)');
  assert.strictEqual(got[1], got[0], 'a 304 reuses the last body as it is');
  assert.equal(s.poll.stats()['/api/orchestrator/inbox?mode=live&limit=200'].notModified, 1);
});

test('after a write the server answers 200 and the new body replaces the kept one', async () => {
  const s = server();
  const got = [];
  s.poll.subscribe('/api/orchestrator/ideas?limit=400', 60000, d => got.push(d));
  await s.advance(0);
  s.write();
  await s.advance(60000);
  assert.equal(got[1].version, 2);
  await s.advance(60000);
  assert.equal(s.sent[2].inm, '"inbox-v2"', 'the new ETag is the one sent next');
  assert.strictEqual(got[2], got[1]);
});

test('getJson is the conditional read custom loaders use (alerts history with its date)', async () => {
  const s = server();
  const a = await s.poll.getJson('/api/orchestrator/alerts/history?date=2026-10-23');
  const b = await s.poll.getJson('/api/orchestrator/alerts/history?date=2026-10-23');
  assert.equal(s.sent[1].inm, '"inbox-v1"');
  assert.strictEqual(b, a);
});

test('no stale display: on a reused body the quote age still counts up from its own timestamp', async () => {
  const s = server();
  const got = [];
  s.poll.subscribe('/api/orchestrator/inbox?mode=live&limit=200', 60000, d => got.push(d));
  await s.advance(0);
  await s.advance(60000);
  assert.strictEqual(got[1], got[0]);
  const item = got[1].items[0];
  const t0 = Date.parse('2026-10-23T05:30:00.000Z');
  const first = M.premiumFacts(item, t0).ageS, later = M.premiumFacts(item, t0 + 60000).ageS;
  assert.equal(first, 60);
  assert.equal(later, 120, 'one minute later the same body reads one minute older');
});

// T-1563: the server's family map (ideas/router.py backtest_families) and the Desk's join
const gateFull = {verdict: 'HOLD', code: 'UNPROVEN_FAMILY', reason: 'STAGED_BREAKDOWN is UNPROVEN (class UNPROVEN)', mode: 'enforce_negative',
  routing: 'HELD_BACKTEST', family: 'STAGED_BREAKDOWN', cell: {own: null}};
const hold = sym => ({family: 'STAGED_BREAKDOWN', code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', status: 'HELD_BACKTEST', gate: 'BACKTEST', mode: 'enforce_negative',
  reason: `SIMULATED ${sym} expectancy after costs is negative`});
const card = (id, sym) => ({event_id: id, status: 'HELD_BACKTEST', payload: {symbol: sym, backtest_gate: {...gateFull}, backtest_hold: hold(sym)}});
const shared = {backtest_gate: gateFull, backtest_hold: {family: 'STAGED_BREAKDOWN', code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', status: 'HELD_BACKTEST', gate: 'BACKTEST', mode: 'enforce_negative'}};
const slim = (id, sym) => ({event_id: id, status: 'HELD_BACKTEST', payload: {symbol: sym, backtest_family: 'STAGED_BREAKDOWN', backtest_gate: {},
  backtest_hold: {reason: hold(sym).reason}}});

test('joinBacktestFamilies rebuilds every held card exactly and leaves the body untouched', () => {
  const body = {view: 'desk', backtest_families: {STAGED_BREAKDOWN: shared}, queue: {held: [slim('a', 'SIM1'), slim('b', 'SIM2')], items: []}};
  const before = JSON.stringify(body);
  const joined = M.joinBacktestFamilies(body);
  assert.equal(JSON.stringify(body), before, 'pure: the polled body is shared with other scripts');
  for (const [i, sym] of [[0, 'SIM1'], [1, 'SIM2']]) {
    const {backtest_family: _ref, ...pay} = joined.queue.held[i].payload;
    assert.deepEqual(pay, card(['a', 'b'][i], sym).payload);
  }
  assert.strictEqual(M.joinBacktestFamilies(body), joined, 'one join per body');
  const old = {view: 'desk', queue: {held: [card('a', 'SIM1')]}};
  assert.strictEqual(M.joinBacktestFamilies(old), old, 'a body without the map is used as it is');
});

test('a mapping both sides carry (backtest_hold.figures) is joined one level down', () => {
  const body = {view: 'desk', backtest_families: {F: {backtest_hold: {family: 'F', figures: {run_id: 'SIMULATED-run', n: 406}}}},
    queue: {held: [{event_id: 'a', payload: {backtest_family: 'F', backtest_hold: {figures: {symbol: 'SIM1'}}}}]}};
  assert.deepEqual(M.joinBacktestFamilies(body).queue.held[0].payload.backtest_hold,
    {family: 'F', figures: {run_id: 'SIMULATED-run', n: 406, symbol: 'SIM1'}});
});

test('the held card says the same with the family map as with the old full records', () => {
  const NOW = Date.parse('2026-10-23T06:00:00.000Z');
  const src = body => ({monitor: body, session: {mode: 'LIVE'}, limits: {}});
  const lineOf = desk => desk.lanes.find(l => l.id === 'care').rows.map(r => [r.key, r.chip && r.chip.text, r.approval && r.approval.reason, M.backtestHoldLine(r.src)]);
  const oldDesk = M.buildDesk(src({view: 'desk', queue: {held: [card('a', 'SIM1'), card('b', 'SIM2')]}}), {now: NOW});
  const newDesk = M.buildDesk(src({view: 'desk', backtest_families: {STAGED_BREAKDOWN: shared}, queue: {held: [slim('a', 'SIM1'), slim('b', 'SIM2')]}}), {now: NOW});
  assert.equal(lineOf(oldDesk).length, 2);
  assert.deepEqual(lineOf(newDesk), lineOf(oldDesk));
});
