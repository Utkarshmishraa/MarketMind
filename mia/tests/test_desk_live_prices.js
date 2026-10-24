// 8 Oct 2026 ("position prices lag"): the desk shows the Tracker's live price (Kite stream tick or the labelled REST
// snapshot) 1 s while a position is open, 15 s otherwise, and refreshes its alerts at once on a new alert sequence.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');

const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const {create, URL_PRICES, MONITOR_URL} = require(path.join(dashboard, 'desk-live-prices.js'));

function fakePoll() {
  const subs = [], refreshed = [];
  return {subs, refreshed, subscribe(url, ms, onData) { const s = {url, ms, onData, live: true}; subs.push(s); return () => { s.live = false; }; },
    refreshNow(url) { refreshed.push(url); return Promise.resolve(); }, active() { return subs.filter(s => s.live); }};
}

test('1 s while a position is open, 15 s when none, through the shared poller', () => {
  const poll = fakePoll();
  let t = 1000;
  const lp = create({poll, now: () => t});
  assert.deepStrictEqual(poll.active().map(s => [s.url, s.ms]), [[URL_PRICES, 15000]]);
  poll.active()[0].onData({alert_seq: 3, items: [{id: 'p1', instrument_token: 11415554, ltp: 167.15, age_seconds: 0.4, source: 'KITE_WS_TICK', delayed: false, pnl: 1200}]});
  assert.deepStrictEqual(poll.active().map(s => s.ms), [1000]);
  poll.active()[0].onData({alert_seq: 3, items: []});
  assert.deepStrictEqual(poll.active().map(s => s.ms), [15000]);
  assert.strictEqual(lp.periodMs, 15000);
});

test('a new alert sequence refreshes the desk monitor at once; the first body does not', () => {
  const poll = fakePoll();
  create({poll});
  poll.active()[0].onData({alert_seq: 5, items: [{id: 'p1', ltp: 1}]});
  poll.active()[0].onData({alert_seq: 5, items: [{id: 'p1', ltp: 1}]});
  assert.deepStrictEqual(poll.refreshed, []);
  poll.active()[0].onData({alert_seq: 6, items: [{id: 'p1', ltp: 1}]});
  assert.deepStrictEqual(poll.refreshed, [MONITOR_URL]);
});

test('overlay: live LTP and P&L, an age that counts up, delayed label kept honest', () => {
  const poll = fakePoll();
  let t = 10_000;
  const lp = create({poll, now: () => t});
  poll.active()[0].onData({alert_seq: 1, quote: {max_age_seconds: 30}, items: [
    {id: 'p1', instrument_token: 9, ltp: 170.5, age_seconds: 0.5, source: 'KITE_WS_TICK', delayed: false, pnl: 900},
    {id: 'p2', instrument_token: 8, ltp: 50, age_seconds: 4, source: 'KITE_REST_POSITIONS', delayed: true, pnl: null}]});
  const row = {position_id: 'p1', ltp: 160, pnl: 100, quote_age_seconds: 12, quote_stale: false};
  const out = lp.overlay(row, t + 2000);
  assert.strictEqual(out.ltp, 170.5); assert.strictEqual(out.pnl, 900); assert.strictEqual(out.quote_age_seconds, 2.5);
  assert.strictEqual(out.price_live, true); assert.strictEqual(row.ltp, 160);           // the monitor row is not mutated
  const byToken = lp.overlay({key: 'x', instrument_token: 8, ltp: 49, pnl: 7}, t + 27_000);
  assert.strictEqual(byToken.price_delayed, true); assert.strictEqual(byToken.pnl, 7);   // unknown P&L never overwrites
  assert.strictEqual(byToken.quote_stale, true);                                        // 31 s > 30 s
  // T-1327: the Tracker's price_label rides along, so the stream's last trade is not called a snapshot
  // and it is not delayed; its age alone never makes it stale (40 s > 30 s): the Tracker's `stale` answer does
  poll.active()[0].onData({alert_seq: 1, quote: {max_age_seconds: 30}, items: [{id: 'p3', ltp: 33.45, age_seconds: 40, source: 'KITE_WS_TICK_LAST', delayed: true,
    stale: false, price_label: 'last trade 11:20:05 · Kite stream (no trade since)'}]});
  const last = lp.overlay({position_id: 'p3', ltp: 33.9, quote_stale: true}, t);
  assert.strictEqual(last.price_source, 'KITE_WS_TICK_LAST'); assert.strictEqual(last.price_label, 'last trade 11:20:05 · Kite stream (no trade since)');
  assert.strictEqual(last.price_delayed, false); assert.strictEqual(last.price_live, false); assert.strictEqual(last.quote_stale, false);
  assert.strictEqual(lp.overlay({position_id: 'p3'}, t + 31_000).quote_stale, true);   // this read itself is 31 s old
});

// Code review 23 Oct #1 (HIGH): a dead feed kept "KITE_WS_TICK_LAST" and the desk forced quote_stale=false on the source
// alone, so a frozen price was never STALE. The desk now follows the Tracker's own `stale` answer.
test('code review #1: the desk follows the Tracker stale flag, never the source', () => {
  const poll = fakePoll();
  const t = 50_000;
  const lp = create({poll, now: () => t});
  poll.active()[0].onData({alert_seq: 1, quote: {max_age_seconds: 30}, items: [
    {id: 'a', ltp: 53, age_seconds: 40, source: 'KITE_WS_TICK_LAST', delayed: true, stale: true, price_label: 'last trade 10:00:05 · Kite stream (no trade since)'},
    {id: 'b', ltp: 53, age_seconds: 60, source: 'KITE_WS_TICK_OLD', delayed: true, stale: true, price_label: 'delayed · last Kite stream tick 10:00:05 (live stream down)'},
    {id: 'c', ltp: 53, age_seconds: 40, source: 'KITE_WS_TICK_LAST', delayed: true}]});
  const a = lp.overlay({position_id: 'a', quote_stale: false}, t);
  assert.strictEqual(a.quote_stale, true);                                             // old code: false
  const b = lp.overlay({position_id: 'b', quote_stale: false}, t);
  assert.strictEqual(b.quote_stale, true); assert.strictEqual(b.price_delayed, true); assert.strictEqual(b.price_live, false);
  assert.strictEqual(lp.overlay({position_id: 'c', quote_stale: true}, t).quote_stale, false);   // no flag: not stale by its age
  assert.strictEqual(lp.overlay({position_id: 'a', quote_state: 'MARKET_CLOSED', quote_stale: false}, t).quote_stale, false);
  const other = {position_id: 'zz', ltp: 1};
  assert.strictEqual(lp.overlay(other, t), other);                                      // no live price: row unchanged
});

test('wiring: loaded after desk-poll and before the desk row model; served by the allowlist; desk-v2 re-renders', () => {
  const html = fs.readFileSync(path.join(dashboard, 'index.html'), 'utf8');
  const at = name => html.indexOf(`/${name}"`);
  assert.ok(at('desk-poll.js') > 0 && at('desk-poll.js') < at('desk-live-prices.js') && at('desk-live-prices.js') < at('desk-rows.js'));
  const api = fs.readFileSync(path.join(__dirname, '../orchestrator/api.py'), 'utf8');
  assert.match(api, /'desk-live-prices'/);
  assert.match(fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8'), /addEventListener\('mia-live-prices'/);
  // T-1655: the row model (positionRow) lives in desk-rows.js, moved from desk-model.js
  assert.match(fs.readFileSync(path.join(dashboard, 'desk-rows.js'), 'utf8'), /MIA_LIVE_PRICES\.overlay\(r, now\)/);
});
