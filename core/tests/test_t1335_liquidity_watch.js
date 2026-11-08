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

test('T-3201: crossing into hard to exit makes one sound and no banner; the retired kind makes none', () => {
  const ctx = {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true};
  const planned = fx.plan(fx.classify({now: NOW, alerts: [WORSE, BETTER], active: [{position_id: 'P1', key: 'P1'}]}), ctx);
  assert.equal(planned.length, 1);
  assert.equal(planned[0].event, 'HARD_TO_EXIT');
  assert.equal(planned[0].sound, 'siren');
  assert.equal(fx.plan(fx.classify({now: NOW, alerts: [BETTER], active: []}), ctx).length, 0);
});
