// T-758 (live 17 Oct 00:40, after midnight): the Desk listed yesterday's ACTION alerts (trail moved, target 1 hit) as
// "N alerts not on a row" on the new day. A previous trading day's non-critical alert that sits on no row is history
// (Review -> Alert history), not an open alert. SAFETY (T-612.3) unchanged: an unacknowledged CRITICAL stays until
// acknowledged, whatever its day, and shows its date. SIMULATED clock and events.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));
const NOW = Date.parse('2026-10-16T19:10:00Z');   // Sat 17 Oct 2026 00:40 IST
const at = isoIst => new Date(isoIst + '+05:30').toISOString();
const monitor = alerts => ({config: {quote_stale_seconds: 120}, active: [], queue: [], alerts});
const src = alerts => ({monitor: monitor(alerts), budget: {}, session: {}, limits: {}, riskDay: {}});

test('yesterday\'s ACTION alerts on no row are not open on the new day; today\'s are', () => {
  const alerts = [
    {event_id: 'y1', event_at: at('2026-10-16T10:31:00'), event_type: 'TRAIL_MOVED', tier: 'action', position_id: 'gone1'},
    {event_id: 'y2', event_at: at('2026-10-16T10:27:00'), event_type: 'TARGET_1_HIT', tier: 'action', position_id: 'gone2'},
    {event_id: 't1', event_at: at('2026-10-17T00:30:00'), event_type: 'TARGET_1_HIT', tier: 'action', position_id: 'gone3'}];
  const d = M.buildDesk(src(alerts), {now: NOW});
  assert.deepEqual(d.looseOpen.map(g => g.id), ['t1']);
});

test('SAFETY: an unacknowledged CRITICAL from yesterday on no row still raises the banner set', () => {
  const alerts = [{event_id: 'c1', event_at: at('2026-10-16T11:29:00'), event_type: 'STOP_HIT', tier: 'critical', position_id: 'gone1'}];
  const d = M.buildDesk(src(alerts), {now: NOW});
  assert.deepEqual(d.critical.map(c => c.group.id), ['c1']);
  assert.deepEqual(d.looseOpen.map(g => g.id), ['c1']);
});

test('watch: yesterday\'s index-levels watch item and observed signal are not current watch rows; today\'s are', () => {
  const y = at('2026-10-16T14:00:00'), t = at('2026-10-17T00:20:00');
  const item = (id, when) => ({event_id: id, category: 'WATCH', event_type: 'WATCHLIST', created_at: when, payload: {symbol: 'NIFTY', bullish_above: 25230.5, kind: 'INDEX_LEVELS'}});
  const d = M.buildDesk({...src([]), queueWatch: [item('wy', y), item('wt', t)],
    observed: {signals: [{signal_id: 'oy', symbol: 'X', triggered_at: y, state: 'TRIGGERED'}, {signal_id: 'ot', symbol: 'Y', triggered_at: t, state: 'TRIGGERED'}]}}, {now: NOW});
  const keys = [...d.rows, ...d.reviewRows].map(r => r.key);   // T-1348: observed signals are Review › Watching rows
  assert.ok(!keys.includes('obs:oy') && keys.includes('obs:ot'), JSON.stringify(keys));
  const watch = keys.filter(k => k.startsWith('watch:'));
  assert.ok(!watch.includes('watch:wy'), JSON.stringify(watch));
});
