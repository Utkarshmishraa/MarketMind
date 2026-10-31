// T-1529: a Desk position's SL and targets come only from the Tracker's level block (level_sources, always set by
// personal_trades.py and passed through by monitor.py). Old code: a row without it fell back to current_stop / targets and
// read the broker GTT triggers as the levels, so a missing block looked like real levels (or "NO STOP"). Now it reads
// "levels UNAVAILABLE"; the ticket's per-lot money for every target comes from levelFacts (one function). SIMULATED data.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dash, 'desk-model.js'));
const V = require(path.join(dash, 'desk-view.js'));
const {positionLevels} = require(path.join(dash, '../position-levels.js'));

const NOW = Date.parse('2026-10-26T06:00:00Z');
const gtt = {status: 'AVAILABLE', triggers: [{label: 'STOP_TRIGGER', trigger: 85, price: 84.9, quantity: 65, covers_position: true},
  {label: 'TARGET_TRIGGER', trigger: 150, price: 149.9, quantity: 65, covers_position: true}]};
const pos = over => ({key: 'p1', position_id: 'p1', tradingsymbol: 'NIFTY26O2725200CE', exchange: 'NFO', kind: 'OPTION', side: 'BUY',
  quantity: 65, lots: 1, lot_size: 65, avg_price: 100, ltp: 110, stop: 90, current_stop: 90, targets: [130], broker_gtt: gtt,
  opened_at: new Date(NOW - 600000).toISOString(), quote_age_seconds: 3, quote_stale: false, alerts: [], ...over});
const desk = r => M.buildDesk({monitor: {config: {quote_stale_seconds: 120}, active: [r], waiting: [], queue: {items: []}, alerts: []},
  session: {mode: 'LIVE', calendar_verified: true}}, {now: NOW});

test('no level block: UNAVAILABLE on the row and in the case file, never the GTT triggers, never NO STOP', () => {
  const row = desk(pos({})).byKey.get('pos:p1');
  assert.equal(row.lvl, 'avg 100.00 · levels UNAVAILABLE (no level block from the Tracker)');
  assert.equal(row.noStop, false);
  assert.equal(row.levelsUnavailable, true);
  const lv = positionLevels(pos({}));
  assert.deepEqual([lv.stop, lv.targets, lv.yoursText], [null, [], '']);   // old: 90, [130] and "your GTT SL 85.00 / T 150.00"
  const step = M.caseSteps(row, {monitor: {active: [row.src]}}, {now: NOW}).find(s => s.id === 'trade');
  assert.equal(step.lines.find(l => l.k === 'Current stop').v, 'levels UNAVAILABLE (no level block from the Tracker)');
});

test('with the level block the row reads it as before', () => {
  const ls = {mia: {source: 'MIA_RULE', stop: 92, targets: [125, 140]}, yours: {gtt_stop: 85, gtt_target: 150}};
  const row = desk(pos({level_sources: ls})).byKey.get('pos:p1');
  assert.equal(row.lvl, 'avg 100.00 · SL 92.00 · T1 125.00 · your GTT SL 85.00 / T 150.00');
  assert.equal(M.positionTargets, undefined);   // the wrapper is gone
});

test('per-lot money of every target from levelFacts (one function)', () => {
  const f = M.levelFacts({entry: 100, stop: 80, targets: [110, 120, 130, 140], lotSize: 65, side: 'BUY', all: true});
  assert.deepEqual(f.map(x => x.perLot), [-1300, 650, 1300, 1950, 2600]);
  assert.equal(M.levelFacts({entry: 100, stop: 80, targets: [110, 120, 130, 140], lotSize: 65}).length, 4);   // default T1-T3
  const ls = {mia: {source: 'MIA_RULE', stop: 80, targets: [110, 120, 130, 140]}};
  const row = desk(pos({level_sources: ls})).byKey.get('pos:p1');
  const t = V.ticketOf(row, [], {monitor: {config: {quote_stale_seconds: 120}}}, NOW);
  assert.deepEqual(t.allTargets.map(x => x.label), ['T1', 'T2', 'T3', 'T4']);
  assert.match(t.allTargets[3].sub, /2,600/);
});
