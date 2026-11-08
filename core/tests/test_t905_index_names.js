// T-905 / SSOT-02: the desk's index-name map is a copy of the one home, core/shared/contracts/kite_names.py
// INDEX_SPOT_NAMES (read here from the Python file), and it knows the Signal Engine's FINNIFTY name "NIFTY FIN SERVICE"
// (T-896). The old three-entry desk map did not, so a FINNIFTY idea and an opposite "NIFTY FIN SERVICE" engine signal
// were not seen as one underlying. SIMULATED fixtures, fixed clock.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../web/lib/desk-logic/desk-rows.js'));
const PY = fs.readFileSync(path.join(__dirname, '../shared/contracts/kite_names.py'), 'utf8');

// a Python dict literal of string keys / values: NAME = {"A": "B", ...} (may span lines)
function pyDict(name) {
  const m = new RegExp(`^${name} = \\{([^}]*)\\}`, 'm').exec(PY);
  assert.ok(m, `kite_names.py defines ${name}`);
  return Object.fromEntries([...m[1].matchAll(/"([^"]+)"\s*:\s*"([^"]+)"/g)].map(x => [x[1], x[2]]));
}

test('desk INDEX_SPOT_NAMES / INDEX_EXCHANGE equal the Python home (kite_names.py)', () => {
  const spot = pyDict('INDEX_SPOT_NAMES');
  assert.ok(Object.keys(spot).length >= 7 && spot.FINNIFTY === 'NIFTY FIN SERVICE', JSON.stringify(spot));
  assert.deepEqual({...M.INDEX_SPOT_NAMES}, spot);
  assert.deepEqual({...M.INDEX_EXCHANGE}, pyDict('INDEX_EXCHANGE'));
});

test('every alias form resolves to the F&O root; stocks and unknown names do not', () => {
  const cases = [['NIFTY', 'NIFTY'], ['NIFTY 50', 'NIFTY'], ['NIFTY_50', 'NIFTY'], ['NSE:NIFTY 50', 'NIFTY'], ['nifty 50 ', 'NIFTY'],
    ['BANKNIFTY', 'BANKNIFTY'], ['NIFTY BANK', 'BANKNIFTY'], ['NIFTY_BANK', 'BANKNIFTY'],
    ['FINNIFTY', 'FINNIFTY'], ['NIFTY FIN SERVICE', 'FINNIFTY'], ['NSE:NIFTY FIN SERVICE', 'FINNIFTY'],
    ['MIDCPNIFTY', 'MIDCPNIFTY'], ['NIFTY MID SELECT', 'MIDCPNIFTY'], ['SENSEX', 'SENSEX'], ['BSE:SENSEX', 'SENSEX']];
  for (const [name, root] of cases) assert.equal(M.indexRoot(name), root, name);
  for (const name of ['RELIANCE', 'NIFTYIT', '', null, undefined]) assert.equal(M.indexRoot(name), null, String(name));
});
