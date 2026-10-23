// T-888 one alert line per event on the Desk: the pure merge of an alerts-fx line (URGENT ...) into a desk CRITICAL line,
// the 3-line cap and the phrase-boundary cut. SIMULATED events only (never market evidence).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const V = require(path.join(dashboard, 'desk-view.js'));
const NOW = Date.parse('2026-10-16T11:30:00+05:30');
const iso = secAgo => new Date(NOW - secAgo * 1000).toISOString();
const alert = (type, extra = {}) => ({event_id: `E-${type}`, event_type: type, tier: 'critical', position_id: 'P1', tradingsymbol: 'SIMNIFTY26OCT25150CE',
  name: 'SIMULATED NIFTY 25150 CE', category: 'PERSONAL_TRADE', event_at: iso(60), ...extra});
const ctx = {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true};
const lines = alerts => fx.plan(fx.classify({now: NOW, alerts, active: []}), ctx).filter(e => e.banner);
const desk = (a, over = {}) => ({id: a.event_id, ids: [a.event_id], type: a.event_type, positionId: a.position_id, ideaId: '', at: Date.parse(a.event_at), ...over});

test('the same event id: the URGENT line merges into the CRITICAL line (one line, the siren plays once from alerts-fx)', () => {
  const a = alert('STOP_HIT'), fxl = lines([a]);
  assert.equal(fxl.length, 1); assert.equal(fxl[0].severity, 'critical'); assert.equal(fxl[0].sound, 'siren');
  const m = fx.mergeAlertLines(fxl, [desk(a)]);
  assert.deepEqual([...m.hidden], [a.event_id]); assert.deepEqual(m.byDesk.get(a.event_id), [a.event_id]);
  // the merge only hides the line: the effect (flash, sound, tab title) is untouched, so exactly one sound plays
  assert.equal(fxl[0].sound, 'siren'); assert.equal(fxl[0].visual, 'flash');
});
test('the same position and event type within the group window merge; another type, position or time does not', () => {
  const a = alert('STOP_HIT'), fxl = lines([a]);
  const other = desk(a, {id: 'D-2', ids: ['D-2']});   // a different server key for the same stop event
  assert.equal(fx.mergeAlertLines(fxl, [other]).byDesk.get('D-2')[0], a.event_id);
  assert.equal(fx.mergeAlertLines(fxl, [desk(a, {id: 'D-3', ids: ['D-3'], at: Date.parse(a.event_at) + 299000})]).hidden.size, 1);
  assert.equal(fx.mergeAlertLines(fxl, [desk(a, {id: 'D-4', ids: ['D-4'], at: Date.parse(a.event_at) + 301000})]).hidden.size, 0, 'outside the 300 s window');
  assert.equal(fx.mergeAlertLines(fxl, [desk(a, {id: 'D-5', ids: ['D-5'], type: 'PLAN_EXIT_REACHED'})]).hidden.size, 0, 'another event type');
  assert.equal(fx.mergeAlertLines(fxl, [desk(a, {id: 'D-6', ids: ['D-6'], positionId: 'P2'})]).hidden.size, 0, 'another position');
  assert.equal(fx.mergeAlertLines(fxl, [desk(a, {id: 'D-7', ids: ['D-7'], positionId: '', ideaId: 'I-1'})]).hidden.size, 0, 'no shared position or idea');
  const ideaLine = lines([alert('STOP_HIT', {idea_id: 'I-1', event_id: 'E-idea'})]);
  assert.equal(fx.mergeAlertLines(ideaLine, [desk(alert('STOP_HIT'), {id: 'D-8', ids: ['D-8'], positionId: '', ideaId: 'I-1'})]).hidden.size, 1, 'the same idea');
  assert.equal(fx.mergeAlertLines(fxl, [desk(a)], 1000).hidden.size, 1, 'the same event id merges whatever the window');
});
test('a line with no desk CRITICAL stays; a STALE PRICE line (no event) never merges; no desk list = nothing merged', () => {
  const fxl = lines([alert('TARGET_1_HIT', {tier: 'action'})]);
  assert.equal(fx.mergeAlertLines(fxl, []).hidden.size, 0);
  assert.equal(fx.mergeAlertLines(fxl, null).hidden.size, 0);
  const stale = fx.plan(fx.classify({now: NOW, alerts: [], active: [{position_id: 'P1', name: 'SIMULATED X', quote_stale: true, quote_age_seconds: 2800}]}), ctx);
  assert.equal(fx.mergeAlertLines(stale, [desk(alert('STOP_HIT'), {type: 'QUOTE_STALE'})]).hidden.size, 0);
});
test('at most 3 non-CRITICAL lines, then "+N more"; expanded or no cap shows every line', () => {
  const items = Array.from({length: 14}, (_, i) => ({id: `x${i}`}));
  assert.deepEqual(fx.capLines(items, 3, false).shown.map(x => x.id), ['x0', 'x1', 'x2']); assert.equal(fx.capLines(items, 3, false).more, 11);
  assert.equal(fx.capLines(items, 3, true).shown.length, 14); assert.equal(fx.capLines(items, 0, false).shown.length, 14);
  assert.deepEqual(fx.capLines(items.slice(0, 3), 3, false), {shown: items.slice(0, 3), more: 0});
  assert.equal(fx.capLines(items.slice(0, 4), 3, false).more, 1);
});
test('banner lines come in short parts: no message over 12 words, so no cut lands inside one', () => {
  const wc = s => s.trim().split(/\s+/).filter(Boolean).length;
  for (const type of ['STOP_HIT', 'TRAILING_STOP_HIT', 'TARGET_1_HIT', 'PLAN_EXIT_REACHED']) {
    const [e] = lines([alert(type, {tier: type.startsWith('TARGET') ? 'action' : 'critical'})]);
    assert.ok(e && e.parts, type); assert.ok(wc(e.parts.message) <= 12, `${type}: ${e.parts.message}`);
    assert.equal(`${e.parts.subject} ${e.parts.message}${e.parts.late}`, e.text, `${type}: the parts read as the full line`);
  }
  assert.equal(lines([alert('STOP_HIT')])[0].parts.message, 'Stop level reached: your plan says exit');
  const [stale] = fx.plan(fx.classify({now: NOW, alerts: [], active: [{position_id: 'P1', name: 'SIMULATED X', quote_stale: true, quote_age_seconds: 2800}]}), ctx);
  assert.ok(wc(stale.parts.message) <= 12, stale.parts.message);
});
test('the desk cut ends on a phrase boundary (old cut: "Stop level reached: your plan")', () => {
  assert.equal(V.phraseCut('Stop level reached: your plan says exit', 12), 'Stop level reached: your plan says exit');
  assert.equal(V.phraseCut('SIMULATED NIFTY 13th w OCT 25150 CE: Stop level reached: your plan says exit', 12), 'SIMULATED NIFTY 13th w OCT 25150 CE: Stop level reached');
  assert.equal(V.phraseCut('one two three four five six seven eight nine ten eleven twelve thirteen', 12), 'one two three four five six seven eight nine ten eleven …');
});
test('desk wiring: the CRITICAL Acknowledge acknowledges the merged line; CRITICAL is never capped or snoozed; the desk plays no sound', () => {
  const js = fs.readFileSync(path.join(dashboard, 'desk-v2.js'), 'utf8');
  assert.doesNotMatch(js, /setDeskLayout|dv-btn-crit/, 'T-1401: the CRITICAL / URGENT lines are the web shell\'s Alert box');
  assert.match(js, /async function ackCritical\(g, row, state\) \{[\s\S]{0,400}MIA_ALERT_FX\.ack\(f\.id/);
  assert.match(js, /act\.id === 'ack'\) return btn\(act\.label, 'dv-btn-small', \(\) => ackCritical\(/);   // the case card's Acknowledge
  assert.doesNotMatch(js, /\.play\(|AudioContext|synth\(/, 'the one sound comes from alerts-fx');
  const fxjs = fs.readFileSync(path.join(dashboard, 'alerts-fx.js'), 'utf8');
  assert.match(fxjs, /const ackAll = \(\) => \{ const away = mergedAway\(bannerEffects\(\)\);/, 'Acknowledge all never acknowledges a line merged into a CRITICAL');
});
