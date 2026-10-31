// T-1480 (design review 23 Oct 2026, proposal 5): for an open or near-entry card the stop, the loss at the stop and the
// distance to what happens next are act-now facts; the case header carries all three (MIA_DESK_VIEW.ticketOf `act`).
// Old code: no `act`, a position's stop cell said "current stop" (no rupees), an idea's distance was a bare "+1.5%" and an
// open trade had none.
// SIMULATED data. Run: node --test mia/tests/test_t1480_act_now.js
const {test} = require('node:test');
const assert = require('node:assert/strict');
const V = require('../web/lib/desk-logic/desk-view.js');
const NOW = Date.parse('2026-10-16T11:30:00+05:30');
const src = {monitor: {config: {quote_stale_seconds: 120}}, session: {mode: 'LIVE'}};
const contract = {tradingsymbol: 'SIMULATED_CE', option_type: 'CE', lot_size: 65, expiry: '2026-10-27'};
const idea = (ask, extra = {}) => ({key: 'q:1', kind: 'idea', name: 'SIMULATED CE', chip: {text: 'DECIDE'}, flags: [], idea: null,
  src: {event_at: new Date(NOW - 300000).toISOString(), payload: {symbol: 'NIFTY', price: 100, contract, detail: {stop: 80, targets: [130, 150]}, ...extra},
    liquidity: ask === null ? undefined : {ask, as_of: new Date(NOW - 17000).toISOString()}}});

test('an idea near its entry: stop, loss per lot at the stop, distance to the entry in words', () => {
  const t = V.ticketOf(idea(99.2), [], src, NOW);
  assert.deepEqual(t.act, {stop: {label: 'Stop', text: '80.00'}, loss: {label: 'Loss at the stop', text: '−₹1,300/lot'}, dist: {label: 'To entry', text: '0.80% to entry'}});
  assert.equal(t.stop.sub, '−₹1,300/lot');
  assert.equal(V.ticketOf(idea(101.5), [], src, NOW).act.dist.text, '1.5% above entry');
  assert.equal(V.ticketOf(idea(101.5), [], src, NOW).now.sub, '1.5% above entry', 'the price now says how far it is from the entry, in words');
  assert.equal(V.ticketOf({...idea(101.5), kind: 'ended'}, [], src, NOW).act, null, 'an ended card has no act-now facts');
  assert.equal(V.ticketOf(idea(null), [], src, NOW).act.dist.text, 'distance to entry unknown (no live price)');
});

test('an open trade: its current stop, the loss per lot there and the distance from the price to the stop', () => {
  const p = {kind: 'position', name: 'SIMULATED position', chip: {text: 'HOLD'}, src: {side: 'BUY', quantity: 65, lot_size: 65, avg_price: 100, current_stop: 90,
    level_sources: {mia: {source: 'MIA_RULE', stop: 90, targets: [130]}}, stop_trailed: true, initial_stop: 85, targets: [130], ltp: 112, quote_age_seconds: 5}};
  const t = V.ticketOf(p, [], src, NOW);
  assert.deepEqual(t.act, {stop: {label: 'Current stop', text: '90.00'}, loss: {label: 'Loss at the stop', text: '−₹650/lot'}, dist: {label: 'To stop', text: '19.6% above the stop'}});
  assert.equal(t.stop.sub, '−₹650/lot'); assert.equal(t.stop.note, 'initial 85.00');
  assert.equal(V.ticketOf({...p, src: {...p.src, ltp: 89}}, [], src, NOW).act.dist.text, 'at or past the stop');
  assert.equal(V.ticketOf({...p, src: {...p.src, current_stop: null, level_sources: null}}, [], src, NOW).act.dist.text, 'no stop set');
});

test('an approaching idea: no stop yet, the distance from the event spot to the trigger', () => {
  const a = {key: 'q:a', kind: 'idea', name: 'SIMULATED APPROACHING', chip: {text: 'WATCH'}, flags: [], idea: null,
    src: {payload: {symbol: 'SBILIFE', event_type: 'APPROACHING', price: 1850.5, contract: null, detail: {level: 1840, spot: 1850.5}}}};
  const t = V.ticketOf(a, [], src, NOW);
  assert.equal(t.act.stop.text, 'not set yet'); assert.equal(t.act.loss.text, 'set with the entry'); assert.equal(t.stop.sub, 'set with the entry');
  assert.equal(t.act.dist.text, '0.57% to trigger (event spot)'); assert.equal(t.act.dist.label, 'To trigger');
  // T-2507: the case header keeps the stop and the distance (here: to the trigger, as no stop is set yet)
  const head = V.caseHead(a, [], t, src, {now: NOW});
  assert.deepEqual(head.cells.map(c => [c.field, c.label, c.value]), [['stop', 'STOP', 'not set yet'], ['dist', 'To trigger', '0.57% to trigger (event spot)']]);
});

test('no act-now facts on information rows', () => {
  const pick = {kind: 'pick', name: 'SIMULATED pick', src: {side: 'BUY', trigger: {level: 101}, levels: {stop: 95, targets: [110]}, ltp: 100}, chip: {text: 'WATCH'}};
  assert.equal(V.ticketOf(pick, [], src, NOW).act, null);
});
