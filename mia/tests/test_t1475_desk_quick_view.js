// T-1475: the Desk row's contract for the app's ONE Contract quick view (SIMULATED rows, never market evidence).
// T-1758: only contractOf is left; the framed Desk's postMessage request / focus bridge is deleted with the old Desk.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const QV = require(path.join(__dirname, '../web/lib/desk-logic/desk-quick-view.js'));
const {contractOf} = QV;

const ROW = {key: 'pos:p3', kind: 'position', symbol: 'NIFTY26O2725000CE', exchange: 'NFO', positionId: 'p3', ideaId: 'I9', segment: 'FNO',
  src: {display_name: 'NIFTY 27th w OCT 25000 CE (SIMULATED)', underlying: 'NIFTY'}};

test('contractOf: only plain contract fields of a Desk row cross to the shell', () => {
  assert.deepEqual(contractOf(ROW), {symbol: 'NIFTY26O2725000CE', exchange: 'NFO', positionId: 'p3', ideaId: 'I9',
    label: 'NIFTY 27th w OCT 25000 CE (SIMULATED)', underlying: 'NIFTY', kind: 'OPTION'});
  assert.equal(contractOf({key: 'x', symbol: null}), null);
  assert.equal(contractOf({symbol: 'RELIANCE', segment: 'STOCK', src: {}}).kind, 'EQUITY');
});

test('T-1758: no framed-Desk bridge is shipped (no request, no message listener)', () => {
  assert.deepEqual(Object.keys(QV), ['contractOf']);
});
