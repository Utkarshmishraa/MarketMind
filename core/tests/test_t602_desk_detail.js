// T-602 / T-826: the shared row model of a /monitor?view=desk entry card when the quote feed is down (the case file's
// loading / failed-read evidence went with the old Desk, T-3266). SIMULATED fixtures only.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const DASH = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(DASH, 'desk-model.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const contract = {tradingsymbol: 'NIFTY26OCT25100CE', option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 25100, instrument_token: 9100, expiry: '2026-10-27'};
const card = (over = {}) => ({event_id: 'e1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: 'SIM e1', event_at: iso(5),
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: 'i-e1', contract, detail: {stop: 80, targets: [130]}},
  risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 101, ask: 101.5, as_of: iso(0.1), lot_size: 65}, ...over});
const src = (item, extra = {}) => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: {}, budget: {one_r: 6000}, ...extra,
  monitor: {version: 'v1', view: 'desk', config: {}, alerts_policy: {enabled: false}, active: [], waiting: [], queue: {items: [item], blocked: [], held: [], watch: []}, alerts: []}});

test('T-826: with the quote feed UNAVAILABLE a no-quote option idea says NO QUOTE · KITE SESSION (not BLOCKED), still not approvable', () => {
  const noQuote = card({liquidity: {verdict: 'NO_QUOTE', reasons: ['Insight has no quote']}, risk_gate: {verdict: 'BLOCK', checks: [{name: 'bid_ask_spread', status: 'UNAVAILABLE'}]}});
  const s = src(noQuote);
  s.monitor.quote_feed = {state: 'UNAVAILABLE', detail: 'Kite session expired: log in to Kite again after 07:35 IST'};
  const row = M.buildDesk(s, {now: NOW}).byKey.get('q:e1');
  assert.equal(row.chip.text, 'NO QUOTE · KITE SESSION');
  assert.equal(row.approval.mode, 'none');
  assert.match(row.approval.reason, /Kite session expired: log in to Kite again after 07:35 IST/);
  delete s.monitor.quote_feed;   // without the feed state the old behaviour stands (no guess about the cause)
  assert.notEqual(M.buildDesk(s, {now: NOW}).byKey.get('q:e1').chip.text, 'NO QUOTE · KITE SESSION');
});

