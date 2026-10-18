// T-911 one alert service: the Desk (desk-model groupAlerts: groups, acknowledge, snooze) and alerts-fx (effects; the app
// shell's global alerts import the same file, components/alerts-global/fx.js) key on the SAME alert id, the alert_key the
// server gives every alert. On the old code the desk keyed a group on its first event id and alerts-fx on each event id, so
// acknowledging on one surface left the other unacknowledged. SIMULATED events only (never market evidence).
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const M = require(path.join(dashboard, 'desk-model.js'));
const NOW = Date.parse('2026-10-19T11:30:00+05:30');
const iso = secAgo => new Date(NOW - secAgo * 1000).toISOString();
const AID = 'a'.repeat(24), AID2 = 'b'.repeat(24);
const row = (extra = {}) => ({event_id: 'E-1', event_type: 'STOP_HIT', tier: 'critical', position_id: 'P1', tradingsymbol: 'SIMNIFTY26OCT25150CE',
  name: 'SIMULATED NIFTY 25150 CE', category: 'PERSONAL_TRADE', event_at: iso(30), alert_id: AID, alert_key: AID, reports: 1, ...extra});
const active = [{position_id: 'P1', key: 'P1', name: 'SIMULATED NIFTY 25150 CE', tradingsymbol: 'SIMNIFTY26OCT25150CE', ltp: 100, avg_price: 110, current_stop: 95}];

test('a server alert: the desk group id and the alerts-fx effect id are the alert key', () => {
  const alerts = [row()];
  const groups = M.groupAlerts(alerts, 300);
  const effects = fx.classify({now: NOW, alerts, active});
  assert.deepEqual(groups.map(g => g.id), [AID]);
  assert.deepEqual(effects.filter(e => e.source === 'alert').map(e => e.id), [AID]);
});

test('a re-fired alert keys on id#2 everywhere, and the group count is the service report count', () => {
  const alerts = [row({event_id: 'E-9', alert_key: `${AID}#2`, reports: 3, event_type: 'TARGET_1_HIT', tier: 'action'})];
  const [g] = M.groupAlerts(alerts, 300);
  assert.equal(g.id, `${AID}#2`); assert.equal(g.count, 3);
  assert.equal(fx.classify({now: NOW, alerts, active}).find(e => e.source === 'alert').id, `${AID}#2`);
});

test('two alerts of the same position and type never fold into one group (each is its own alert)', () => {
  const alerts = [row({event_type: 'TARGET_1_HIT', tier: 'action'}), row({event_id: 'E-2', alert_id: AID2, alert_key: AID2, event_type: 'TARGET_1_HIT', tier: 'action', event_at: iso(20)})];
  assert.deepEqual(M.groupAlerts(alerts, 300).map(g => g.id).sort(), [AID, AID2]);
});

test('a row stored before T-911 (no alert key) groups and keys as before', () => {
  const alerts = [row({alert_id: undefined, alert_key: undefined})];
  assert.equal(M.groupAlerts(alerts, 300)[0].id, 'E-1');
  assert.equal(fx.classify({now: NOW, alerts, active}).find(e => e.source === 'alert').id, 'E-1');
});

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

test('the desk CRITICAL line and the alerts-fx line merge by the shared alert id (one line, one acknowledgement)', () => {
  const a = row();
  const ctx = {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true};
  const lines = fx.plan(fx.classify({now: NOW, alerts: [a], active}), ctx).filter(e => e.banner);
  const [g] = M.groupAlerts([a], 300);
  const m = fx.mergeAlertLines(lines, [{id: g.id, ids: g.ids, type: a.event_type, positionId: 'P-other', ideaId: '', at: 0}]);
  assert.deepEqual([...m.hidden], [AID]);
});
