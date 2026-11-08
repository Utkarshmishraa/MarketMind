// T-1563 held-card family join, SIMULATED payloads (never market evidence). Old code: desk-model had no
// joinBacktestFamilies, so a held card of the new body lost its family's backtest values. (T-3266: the old Desk poller and
// its ETag tests went with it; the one conditional read is lib/get-json.js, tests/t1564-get-json-etag.test.js.)
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));

// T-1563: the server's family map (ideas/router.py backtest_families) and the Desk's join
const gateFull = {verdict: 'HOLD', code: 'UNPROVEN_FAMILY', reason: 'STAGED_BREAKDOWN is UNPROVEN (class UNPROVEN)', mode: 'enforce_negative',
  routing: 'HELD_BACKTEST', family: 'STAGED_BREAKDOWN', cell: {own: null}};
const hold = sym => ({family: 'STAGED_BREAKDOWN', code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', status: 'HELD_BACKTEST', gate: 'BACKTEST', mode: 'enforce_negative',
  reason: `SIMULATED ${sym} expectancy after costs is negative`});
const card = (id, sym) => ({event_id: id, status: 'HELD_BACKTEST', payload: {symbol: sym, backtest_gate: {...gateFull}, backtest_hold: hold(sym)}});
const shared = {backtest_gate: gateFull, backtest_hold: {family: 'STAGED_BREAKDOWN', code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', status: 'HELD_BACKTEST', gate: 'BACKTEST', mode: 'enforce_negative'}};
const slim = (id, sym) => ({event_id: id, status: 'HELD_BACKTEST', payload: {symbol: sym, backtest_family: 'STAGED_BREAKDOWN', backtest_gate: {},
  backtest_hold: {reason: hold(sym).reason}}});

test('joinBacktestFamilies rebuilds every held card exactly and leaves the body untouched', () => {
  const body = {view: 'desk', backtest_families: {STAGED_BREAKDOWN: shared}, queue: {held: [slim('a', 'SIM1'), slim('b', 'SIM2')], items: []}};
  const before = JSON.stringify(body);
  const joined = M.joinBacktestFamilies(body);
  assert.equal(JSON.stringify(body), before, 'pure: the polled body is shared with other scripts');
  for (const [i, sym] of [[0, 'SIM1'], [1, 'SIM2']]) {
    const {backtest_family: _ref, ...pay} = joined.queue.held[i].payload;
    assert.deepEqual(pay, card(['a', 'b'][i], sym).payload);
  }
  assert.strictEqual(M.joinBacktestFamilies(body), joined, 'one join per body');
  const old = {view: 'desk', queue: {held: [card('a', 'SIM1')]}};
  assert.strictEqual(M.joinBacktestFamilies(old), old, 'a body without the map is used as it is');
});

test('a mapping both sides carry (backtest_hold.figures) is joined one level down', () => {
  const body = {view: 'desk', backtest_families: {F: {backtest_hold: {family: 'F', figures: {run_id: 'SIMULATED-run', n: 406}}}},
    queue: {held: [{event_id: 'a', payload: {backtest_family: 'F', backtest_hold: {figures: {symbol: 'SIM1'}}}}]}};
  assert.deepEqual(M.joinBacktestFamilies(body).queue.held[0].payload.backtest_hold,
    {family: 'F', figures: {run_id: 'SIMULATED-run', n: 406, symbol: 'SIM1'}});
});

test('the held card says the same with the family map as with the old full records', () => {
  const NOW = Date.parse('2026-10-23T06:00:00.000Z');
  const src = body => ({monitor: body, session: {mode: 'LIVE'}, limits: {}});
  const lineOf = desk => desk.lanes.find(l => l.id === 'watch').rows.map(r => [r.key, r.chip && r.chip.text, r.approval && r.approval.reason, M.backtestHoldLine(r.src)]);
  const oldDesk = M.buildDesk(src({view: 'desk', queue: {held: [card('a', 'SIM1'), card('b', 'SIM2')]}}), {now: NOW});
  const newDesk = M.buildDesk(src({view: 'desk', backtest_families: {STAGED_BREAKDOWN: shared}, queue: {held: [slim('a', 'SIM1'), slim('b', 'SIM2')]}}), {now: NOW});
  assert.equal(lineOf(oldDesk).length, 2);
  assert.deepEqual(lineOf(newDesk), lineOf(oldDesk));
});
