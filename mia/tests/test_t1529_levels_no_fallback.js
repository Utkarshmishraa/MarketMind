// T-1529: the ticket's per-lot money for every target comes from levelFacts (one function). SIMULATED data. (T-2507 B2:
// the Desk's position rows and their level-block reading left with the trades lane; Trades owns open positions.)
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const M = require(path.join(dash, 'desk-model.js'));
const V = require(path.join(dash, 'desk-view.js'));

const NOW = Date.parse('2026-10-26T06:00:00Z');

test('per-lot money of every target from levelFacts (one function)', () => {
  const f = M.levelFacts({entry: 100, stop: 80, targets: [110, 120, 130, 140], lotSize: 65, side: 'BUY', all: true});
  assert.deepEqual(f.map(x => x.perLot), [-1300, 650, 1300, 1950, 2600]);
  assert.equal(M.levelFacts({entry: 100, stop: 80, targets: [110, 120, 130, 140], lotSize: 65}).length, 4);   // default T1-T3
  // the ticket's every target reads the same function (T-2507 B2: an idea ticket; open positions are Trades')
  const row = {kind: 'waiting', name: 'SIMULATED waiting', chip: {text: 'MONITORING'}, src: {idea: {entry: 100, stop: 80, targets: [110, 120, 130, 140],
    contract: {tradingsymbol: 'NIFTY26O2725200CE', option_type: 'CE', lot_size: 65}}}};
  const t = V.ticketOf(row, [], {monitor: {config: {quote_stale_seconds: 120}}}, NOW);
  assert.deepEqual(t.allTargets.map(x => x.label), ['T1', 'T2', 'T3', 'T4']);
  assert.match(t.allTargets[3].sub, /2,600/);
});
