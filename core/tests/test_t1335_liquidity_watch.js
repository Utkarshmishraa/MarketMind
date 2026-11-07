// T-1335 (owner 22 Oct 2026 13:45: "kept under check and watch for liquidity"): the one alert service's liquidity watch
// kinds on the Desk. LIQUIDITY_WORSENED ("harder to exit") on an open option position and LIQUIDITY_IMPROVED ("easier to
// exit") on a position or a pending idea card: each with its own label, the ACTION tier the service fired it with, the
// facts of the fresh read (or UNAVAILABLE with the reason and age while a stale read holds it), on the row it is about,
// and no sound (alerts-fx maps neither kind). Old Desk: no such kinds (plain unknown rows). SIMULATED values only.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dashboard, 'desk-model.js'));
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const R = require(path.join(dashboard, 'desk-rows.js'));

const NOW = Date.parse('2026-10-22T10:30:00+05:30');
const at = s => new Date(NOW - s * 1000).toISOString();
const limits = {max_spread_pct: 2, min_volume_lots: 100, min_oi_lots: 500};
const WORSE = {event_id: 'liq-w', event_type: 'LIQUIDITY_WORSENED', kind: 'LIQUIDITY_WORSENED', severity: 'action', alert_key: 'k-w',
  position_id: 'P1', tradingsymbol: 'SIMX26OCT100CE', category: 'PERSONAL_TRADE', status: 'ALERT_ONLY', event_at: at(30),
  alert_detail: {read: 'FRESH', age_s: 4, verdict: 'THIN', bid: 9.0, spread_pct: 5.26, volume_lots: 240, oi_lots: 900, limits}};
const HELD = {...WORSE, alert_detail: {read: 'UNAVAILABLE', reason: 'STALE_CACHE copy of an earlier read (a fresh read is being fetched)', age_s: 95}};
const BETTER = {event_id: 'liq-i', event_type: 'LIQUIDITY_IMPROVED', kind: 'LIQUIDITY_IMPROVED', severity: 'action', alert_key: 'k-i',   // T-3201: stored rows of a retired kind
  idea_id: 'I1', tradingsymbol: 'SIMY26OCT200PE', category: 'OPTION_IDEA', status: 'ALERT_ONLY', event_at: at(10),
  alert_detail: {read: 'FRESH', age_s: 3, verdict: 'OK', bid: 9.95, spread_pct: 1.0, volume_lots: 400, oi_lots: 2000, limits}};

test('liquidity watch kinds have their own labels and plain lines', () => {
  assert.equal(M.SERVICE_ALERT_KINDS.LIQUIDITY_WORSENED.label, 'Hard to exit');
  assert.equal(M.serviceAlertText(WORSE), 'hard to exit: bid 9.00 · spread 5.3% (max 2%) · volume 240 lots (min 100) · OI 900 lots (min 500) · quote 4 s old');
  assert.equal(M.serviceAlertText(HELD), 'hard to exit: still open, no fresh quote (UNAVAILABLE: STALE_CACHE copy of an earlier read (a fresh read is being fetched); last quote 95 s old)');
  assert.match(M.serviceAlertText({...WORSE, alert_detail: {...WORSE.alert_detail, bid: null}}), /^hard to exit: no bid/);
  assert.equal(M.tierOfAlert(WORSE), 'action');
});

test('each alert sits on the row it is about: the position (shared row model), and the pending idea card', () => {
  const contract = {tradingsymbol: 'SIMY26OCT200PE', option_type: 'PE', lot_size: 1000, underlying: 'SIMY', strike: 200, expiry: '2026-10-27'};
  const src = {monitor: {active: [{key: 'P1', position_id: 'P1', tradingsymbol: 'SIMX26OCT100CE', name: 'SIMULATED X OCT 100 CE', exchange: 'NFO',
    side: 'BUY', quantity: 1000, lots: 1, avg_price: 10, ltp: 9.5, stop: 8, targets: [12], opened_at: at(900), quote_age_seconds: 3, status: 'OPEN'}],
  alerts: [WORSE, BETTER], waiting: [], queue: {items: [{event_id: 'e1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(60),
    title: 'SIMULATED Y', payload: {symbol: 'SIMY', event_type: 'IDEA', price: 10, idea_id: 'I1', contract, detail: {stop: 8, targets: [12]}},
    risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 9.95, ask: 10.05, as_of: at(3), lot_size: 1000}}], blocked: [], held: [], watch: []}}, ideas: []};
  const rows = R.buildDesk(src, {now: NOW});
  assert.deepEqual(rows.byKey.get('pos:P1').alerts.map(g => M.alertKindOf(g.latest)), ['LIQUIDITY_WORSENED']);
  const desk = M.buildDesk(src, {now: NOW});
  const kindsOn = key => desk.byKey.get(key).alerts.map(g => M.alertKindOf(g.latest));
  // T-2507 B2: the Desk has no trade row, and the trade's alert is not on its "alerts not on a row" line either
  assert.equal(desk.byKey.has('pos:P1'), false);
  assert.deepEqual(desk.loose.map(g => M.alertKindOf(g.latest)), []);
  assert.deepEqual(kindsOn('q:e1'), []);   // T-3201: a stored row of the retired kind shows nowhere
});

test('T-3201: crossing into hard to exit makes one sound and no banner; the retired kind makes none', () => {
  const ctx = {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true};
  const planned = fx.plan(fx.classify({now: NOW, alerts: [WORSE, BETTER], active: [{position_id: 'P1', key: 'P1'}]}), ctx);
  assert.equal(planned.length, 1);
  assert.equal(planned[0].event, 'HARD_TO_EXIT');
  assert.equal(planned[0].sound, 'siren');
  assert.equal(fx.plan(fx.classify({now: NOW, alerts: [BETTER], active: []}), ctx).length, 0);
});
