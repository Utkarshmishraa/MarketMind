// T-888 one alert line per event on the Desk: the pure merge of an alerts-fx line (URGENT ...) into a desk CRITICAL line,
// the 3-line cap and the phrase-boundary cut. SIMULATED events only (never market evidence).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../web/lib/desk-logic');
const fx = require(path.join(dashboard, 'alerts-fx.js'));
const NOW = Date.parse('2026-10-16T11:30:00+05:30');
const iso = secAgo => new Date(NOW - secAgo * 1000).toISOString();
const alert = (type, extra = {}) => ({event_id: `E-${type}`, event_type: type, tier: 'critical', position_id: 'P1', tradingsymbol: 'SIMNIFTY26OCT25150CE',
  name: 'SIMULATED NIFTY 25150 CE', category: 'PERSONAL_TRADE', event_at: iso(60), ...extra});
const ctx = {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true};
const lines = alerts => fx.plan(fx.classify({now: NOW, alerts, active: []}), ctx).filter(e => e.banner);
const desk = (a, over = {}) => ({id: a.event_id, ids: [a.event_id], type: a.event_type, positionId: a.position_id, ideaId: '', at: Date.parse(a.event_at), ...over});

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
