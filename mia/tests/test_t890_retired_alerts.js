// T-890 (owner 16 Oct: no personal rules): daily budget / daily loss limit alerts stored before T-882 / T-887 removed
// those limits are history. The Desk never shows, counts, banners or sounds them. SIMULATED events only.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(dashboard, 'desk-model.js'));
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const NOW = Date.parse('2026-10-16T10:30:00+05:30');
// T-905 / SSOT-04: the list comes from its one home, config/alerts.yaml retired.events (was a pinned literal)
const RETIRED = (() => {
  const yaml = require('node:fs').readFileSync(path.join(__dirname, '../config/alerts.yaml'), 'utf8');
  const block = yaml.slice(yaml.search(/^retired:/m));
  const list = block.slice(block.indexOf('events: [') + 9, block.indexOf(']'));
  return list.replace(/#[^\n]*/g, '').split(/[\s,]+/).filter(Boolean);
})();
assert.ok(RETIRED.length >= 7, `retired list read from alerts.yaml: ${RETIRED}`);
const ev = (type, i) => ({event_id: `r${i}`, event_type: type, event_at: new Date(NOW - 60000).toISOString(), tier: 'critical', position_id: `DAY-${i}`, category: 'PERSONAL_TRADE'});

test('the desk model drops retired personal-limit alerts before grouping (no row, no loose line, no count)', () => {
  assert.deepEqual([...M.RETIRED_ALERT_TYPES].sort(), [...RETIRED].sort());
  const live = {event_id: 's1', event_type: 'STOP_HIT', event_at: new Date(NOW - 30000).toISOString(), tier: 'critical', position_id: 'p1'};
  const groups = M.groupAlerts([...RETIRED.map(ev), live], 300);
  assert.deepEqual(groups.map(g => g.latest.event_type), ['STOP_HIT']);
});

test('alerts-fx makes no sound, banner or flash for a retired personal-limit alert; a stop hit still sirens', () => {
  const effects = fx.classify({now: NOW, alerts: RETIRED.map(ev), active: []});
  assert.deepEqual(effects, []);
  const ctx = {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true};
  const stop = fx.plan(fx.classify({now: NOW, alerts: [{...ev('STOP_HIT', 9), position_id: 'p1'}], active: []}), ctx);
  assert.ok(stop.some(e => e.sound === 'siren'), JSON.stringify(stop));
});
