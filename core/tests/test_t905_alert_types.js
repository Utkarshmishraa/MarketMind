// T-905 / SSOT-03 + SSOT-04: config/alerts.yaml is the one home of alert tiers and retired types. Every critical /
// action type has a Desk effect in alerts-fx.js (TIME_EXIT / EXPIRY_EXIT had none: a held idea's exit made no sound and
// no banner), no retired type has one, and the desk's retired list equals the yaml list. SIMULATED events only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const YAML = fs.readFileSync(path.join(__dirname, '../config/alerts.yaml'), 'utf8');
const NOW = Date.parse('2026-10-17T10:30:00+05:30');

// the flow list `events: [...]` of a block (`  critical:` under tiers, or top-level `retired:`); comments stripped
function events(header) {
  const at = YAML.search(header);
  assert.ok(at >= 0, `alerts.yaml has ${header}`);
  const block = YAML.slice(at);
  const list = block.slice(block.indexOf('events: [') + 9, block.indexOf(']'));
  return list.replace(/#[^\n]*/g, '').split(/[\s,]+/).filter(Boolean);
}
const CRITICAL = events(/^ {2}critical:/m), ACTION = events(/^ {2}action:/m), IDEA_ACTION = events(/^ {2}idea_action:/m);
const RETIRED = events(/^retired:/m);
const ctx = (over = {}) => ({fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true, ...over});

test('the yaml lists parse (guards the parser itself)', () => {
  assert.ok(CRITICAL.includes('STOP_HIT') && CRITICAL.includes('TIME_EXIT') && CRITICAL.includes('EXPIRY_EXIT'), CRITICAL.join());
  assert.ok(ACTION.includes('STOP_TO_COST') && ACTION.includes('WATCH_LOST'), ACTION.join());
  assert.ok(RETIRED.includes('LIMIT_LOSS_EXIT') && RETIRED.includes('LIMIT_STOP_ADVISED'), RETIRED.join());
});

test('every alerts.yaml critical / action / idea_action type has an alerts-fx effect (no silent tier type)', () => {
  const missing = [...CRITICAL, ...ACTION, ...IDEA_ACTION].filter(t => !fx.CONFIG.alert_types[t]);
  assert.deepEqual(missing, [], `alerts.yaml tier types with no Desk sound / banner mapping: ${missing}`);
  for (const t of [...CRITICAL, ...ACTION]) assert.ok(fx.CONFIG.events[fx.CONFIG.alert_types[t]], `${t} -> a defined effect event`);
  // a CRITICAL tier type is a CRITICAL effect with a banner and a sound (D-24: exits always sound)
  for (const t of CRITICAL) {
    const e = fx.CONFIG.events[fx.CONFIG.alert_types[t]];
    assert.deepEqual([e.severity, e.banner, Boolean(e.sound)], ['critical', true, true], t);
  }
});

test('no retired type has an effect, and no retired type is a live tier', () => {
  for (const t of RETIRED) {
    assert.equal(fx.CONFIG.alert_types[t], undefined, `${t} is retired: no sound, banner or flash`);
    assert.ok(![...CRITICAL, ...ACTION, ...IDEA_ACTION].includes(t), `${t} is retired and also in a tier`);
  }
});

test('a held core idea that hits TIME_EXIT / EXPIRY_EXIT sounds, banners and flashes like a plan exit', () => {
  // the user holds the idea: an open position linked to the idea (no position_id on the idea's own alert row)
  const active = [{position_id: 'P7', key: 'P7', name: 'SIMULATED NIFTY 25000 CE', tradingsymbol: 'NIFTY26O2025000CE', link: {idea_id: 'IDEA-1'}}];
  for (const type of ['TIME_EXIT', 'EXPIRY_EXIT']) {
    const a = {event_id: `E-${type}`, event_type: type, idea_id: 'IDEA-1', category: 'OPTION_IDEA', tier: 'critical',
      symbol: 'NIFTY', event_at: new Date(NOW - 5000).toISOString()};
    const [e] = fx.plan(fx.classify({now: NOW, alerts: [a], active}), ctx());
    assert.ok(e, `${type}: an effect (old code: none, the type had no alert_types mapping)`);
    assert.deepEqual([e.severity, e.sound, e.banner, e.visual], ['critical', 'coins', true, 'flash'], type);
    const [quiet] = fx.plan(fx.classify({now: NOW, alerts: [a], active}), ctx({quiet: true}));
    assert.ok(quiet && quiet.sound, `${type} sounds in the opening quiet window`);
  }
});

test('STOP_TO_COST (action tier) is a quiet profit-protected effect with its own words', () => {
  const a = {event_id: 'E-STC', event_type: 'STOP_TO_COST', position_id: 'P1', category: 'PERSONAL_TRADE', name: 'SIMULATED X',
    event_at: new Date(NOW - 5000).toISOString()};
  const [e] = fx.plan(fx.classify({now: NOW, alerts: [a], active: []}), ctx());
  assert.ok(e, 'STOP_TO_COST has an effect');
  assert.equal(e.severity, 'good');
  assert.equal(e.banner, false);
  assert.match(e.text, /Stop moved to cost/);
});

test('T-1040 PLAN_EXIT_OVERDUE (critical tier) re-fires like the plan exit: coins and a banner', () => {
  const a = {event_id: 'E-OVR', event_type: 'PLAN_EXIT_OVERDUE', position_id: 'P1', idea_id: 'IDEA-1', category: 'OPTION_IDEA',
    name: 'SIMULATED X', event_at: new Date(NOW - 5000).toISOString()};
  const [e] = fx.plan(fx.classify({now: NOW, alerts: [a], active: []}), ctx());
  assert.ok(e, 'PLAN_EXIT_OVERDUE has an effect');
  assert.deepEqual([e.sound, e.banner], ['coins', true]);
  assert.match(e.text, /Still holding after your plan ended/);
});

test('T-1041 ENTRY_DETECTED (action tier) is shown quietly: no sound, no banner', () => {
  const a = {event_id: 'E-ENT', event_type: 'ENTRY_DETECTED', position_id: 'P1', idea_id: 'IDEA-1', category: 'OPTION_IDEA',
    name: 'SIMULATED X', event_at: new Date(NOW - 5000).toISOString()};
  const [e] = fx.plan(fx.classify({now: NOW, alerts: [a], active: []}), ctx());
  assert.ok(e, 'ENTRY_DETECTED has an effect');
  assert.deepEqual([Boolean(e.sound), e.banner], [false, false]);
  assert.match(e.text, /Entry found/);
});

test('T-2132 the system tier (SERVICE_DOWN) is a CRITICAL effect with siren and banner, and classify never doubles it', () => {
  const SYSTEM = events(/^ {2}system:/m);
  assert.ok(SYSTEM.includes('SERVICE_DOWN'), SYSTEM.join());   // old yaml: no system tier (SERVICE_DOWN tiered INFO)
  for (const t of SYSTEM) {
    const e = fx.CONFIG.events[fx.CONFIG.alert_types[t]];
    assert.ok(e, `${t} -> an alerts-fx effect`);
    assert.deepEqual([e.severity, e.banner, Boolean(e.sound)], ['critical', true, true], t);
  }
  // not about a held position: the trade rules (classify) skip it; service-alerts.js plans it once
  const a = {event_id: 'E-SVC', event_type: 'SERVICE_DOWN', category: 'SERVICE', title: 'SIMULATED trades restarted',
    event_at: new Date(NOW - 5000).toISOString()};
  assert.deepEqual(fx.classify({now: NOW, alerts: [a], active: []}), []);
});

test('T-3190 the data tier (CAPTURE_LOSS) has its own effect: watch (warn), one soft sound, no banner, never the siren', () => {
  const DATA = events(/^ {2}data:/m);
  // old yaml: no data tier (a capture loss was a SERVICE_DOWN); T-3353 added the backup drive not attached
  assert.deepEqual(DATA, ['CAPTURE_LOSS', 'BACKUP_DRIVE_MISSING']);
  for (const t of DATA) {
    const e = fx.CONFIG.events[fx.CONFIG.alert_types[t]];
    assert.ok(e, `${t} -> an alerts-fx effect`);
    assert.deepEqual([e.severity, e.banner, e.sound], ['warn', false, 'consider'], t);
  }
  const a = {event_id: 'E-CAP', event_type: 'CAPTURE_LOSS', category: 'DATA', title: 'SIMULATED data lost',
    event_at: new Date(NOW - 5000).toISOString()};
  assert.deepEqual(fx.classify({now: NOW, alerts: [a], active: []}), []);
});
