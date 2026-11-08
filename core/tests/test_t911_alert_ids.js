// T-911 one alert service: the Desk (desk-model groupAlerts: groups, acknowledge, snooze) and alerts-fx (effects; the app
// shell's global alerts import the same file, components/alerts-global/fx.js) key on the SAME alert id, the alert_key the
// server gives every alert. On the old code the desk keyed a group on its first event id and alerts-fx on each event id, so
// acknowledging on one surface left the other unacknowledged. SIMULATED events only (never market evidence).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const NOW = Date.parse('2026-10-19T11:30:00+05:30');
const iso = secAgo => new Date(NOW - secAgo * 1000).toISOString();
const AID = 'a'.repeat(24), AID2 = 'b'.repeat(24);
const row = (extra = {}) => ({event_id: 'E-1', event_type: 'STOP_HIT', tier: 'critical', position_id: 'P1', tradingsymbol: 'SIMNIFTY26OCT25150CE',
  name: 'SIMULATED NIFTY 25150 CE', category: 'PERSONAL_TRADE', event_at: iso(30), alert_id: AID, alert_key: AID, reports: 1, ...extra});
const active = [{position_id: 'P1', key: 'P1', name: 'SIMULATED NIFTY 25150 CE', tradingsymbol: 'SIMNIFTY26OCT25150CE', ltp: 100, avg_price: 110, current_stop: 95}];

test('server Desk checks replace the browser derivation and carry the service id', () => {
  const derived = [{alert_id: AID2, alert_key: AID2, kind: 'QUOTE_STALE', position_id: 'P1', detail: {quote_age_seconds: 200}}];
  const stale = [{...active[0], quote_stale: true, quote_age_seconds: 200}];
  const server = fx.classify({now: NOW, alerts: [], active: stale, derived}).filter(e => e.source === 'derived');
  assert.deepEqual(server.map(e => [e.id, e.event]), [[AID2, 'QUOTE_STALE']]);
  assert.match(server[0].detail, /^STALE PRICE \(3 min old\)/);
  // the old browser id d:<pos>:STALE only when the server sent no list (an older server)
  assert.deepEqual(fx.classify({now: NOW, alerts: [], active: stale}).filter(e => e.source === 'derived').map(e => e.id), ['d:P1:STALE']);
  // an empty server list means no check holds: nothing is derived in the browser
  assert.deepEqual(fx.classify({now: NOW, alerts: [], active: stale, derived: []}).filter(e => e.source === 'derived'), []);
});

