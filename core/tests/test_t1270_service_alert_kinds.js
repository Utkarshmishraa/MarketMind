// T-1270: the Desk shows the one alert service's own kinds (ideas/alerts/kinds.py, T-1187): SIGNAL_INVALIDATED
// ("idea cancelled: <underlying> broke <level>") and MONITORING_FAILED ("monitoring failed: <reason>"), each with its own
// label, the colour of the severity the service fired it with and a plain line. Before: the invalidated idea read as a
// plain "idea cancelled" INFO row and a monitoring failure made no sound, banner or line. SIMULATED values only.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dashboard, 'desk-model.js'));
const fx = require(path.join(dashboard, 'alerts-fx.js'));

const NOW = Date.parse('2026-10-22T10:30:00+05:30');
const at = s => new Date(NOW - s * 1000).toISOString();
const INVALIDATED = {event_id: 'ev-inv', event_type: 'IDEA_CANCELLED', kind: 'SIGNAL_INVALIDATED', severity: 'action', tier: 'info',
  alert_key: 'k-inv', idea_id: 'I-SIM', symbol: 'NIFTY', category: 'OPTION_IDEA', event_at: at(30),
  alert_detail: {reason: 'UNDERLYING_INVALIDATION', invalidation: 24500, underlying: 24480.5}};
const MONITORING = {event_id: 'monitor:1', event_type: 'MONITORING_FAILED', kind: 'MONITORING_FAILED', severity: 'action', tier: 'info',
  alert_key: 'k-mon', category: 'MONITOR', status: 'ALERT_ONLY', title: 'Desk monitoring failed', event_at: at(20),
  alert_detail: {causes: ['POSITIONS_UNREADABLE', 'PASS_FAILED']}};

test('each service kind has its own label and plain line', () => {
  assert.equal(M.SERVICE_ALERT_KINDS.SIGNAL_INVALIDATED.label, 'Idea cancelled');
  assert.equal(M.SERVICE_ALERT_KINDS.MONITORING_FAILED.label, 'Monitoring failed');
  assert.match(M.serviceAlertText(INVALIDATED), /^idea cancelled: NIFTY broke 24,500(\.00)? \(closed 24,480\.5/);
  assert.equal(M.serviceAlertText(MONITORING), 'monitoring failed: your open positions could not be read; the Desk check could not run');
  assert.equal(M.alertKindOf(INVALIDATED), 'SIGNAL_INVALIDATED');   // the inbox type stays IDEA_CANCELLED; kind wins
  assert.equal(M.serviceAlertText({event_type: 'STOP_HIT'}), null);   // other kinds keep their own words
});

test('missing facts are said, never invented', () => {
  assert.equal(M.serviceAlertText({kind: 'MONITORING_FAILED', alert_detail: {}}), 'monitoring failed: reason not reported');
  assert.equal(M.serviceAlertText({kind: 'SIGNAL_INVALIDATED', alert_detail: {}}),
    'idea cancelled: the underlying broke its stop level (level not reported)');   // T-3080: one plain word, the stop
});

test("the tier is the service's severity, and the tone follows it", () => {
  assert.equal(M.tierOfAlert(INVALIDATED), 'action');   // old: the server's INFO stamp for an unheld idea
  assert.equal(M.tierOfAlert(MONITORING), 'action');
  assert.equal(M.tierOfAlert({...MONITORING, severity: 'critical'}), 'critical');
  assert.equal(M.tierOfAlert({event_type: 'STOP_HIT', tier: 'critical', severity: 'info'}), 'critical');   // others: unchanged
  assert.deepEqual(['critical', 'action', 'info'].map(M.severityTone), ['t-crit', 't-act', 't-info']);
});

test('a monitoring failure on no row is an open loose ACTION alert today (listed on the alert line)', () => {
  const src = {monitor: {active: [], alerts: [INVALIDATED, MONITORING], queue: {items: []}}, ideas: []};
  const desk = M.buildDesk(src, {now: NOW});
  const kinds = desk.looseOpen.map(g => M.alertKindOf(g.latest)).sort();
  assert.ok(kinds.includes('MONITORING_FAILED'), JSON.stringify(kinds));
  assert.ok(desk.looseOpen.every(g => g.tier === 'action'));
});

test('MONITORING_FAILED raises a banner like WATCH_LOST; an unheld invalidated idea makes no sound', () => {
  const ctx = {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true};
  const [e] = fx.plan(fx.classify({now: NOW, alerts: [MONITORING], active: []}), ctx);
  assert.ok(e, 'old code: no effect (MONITORING_FAILED had no alert_types mapping)');
  assert.deepEqual([e.event, e.banner, e.sound], ['MONITORING_FAILED', true, 'consider']);
  assert.equal(fx.plan(fx.classify({now: NOW, alerts: [INVALIDATED], active: []}), ctx).length, 0);
});
