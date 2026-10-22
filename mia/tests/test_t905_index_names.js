// T-905 / SSOT-02: the desk's index-name map is a copy of the one home, mia/market_contracts/kite_names.py
// INDEX_SPOT_NAMES (read here from the Python file), and it knows the Signal Engine's FINNIFTY name "NIFTY FIN SERVICE"
// (T-896). The old three-entry desk map did not, so a FINNIFTY idea and an opposite "NIFTY FIN SERVICE" engine signal
// were not seen as one underlying. SIMULATED fixtures, fixed clock.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const M = require(path.join(__dirname, '../orchestrator/dashboard/desk-model.js'));
const PY = fs.readFileSync(path.join(__dirname, '../market_contracts/kite_names.py'), 'utf8');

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

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const idea = (id, type) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: `SIM ${id}`, event_at: iso(5),
  payload: {symbol: 'FINNIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, detail: {stop: 80, targets: [130]},
    contract: {tradingsymbol: `FINNIFTY26OCT${id}${type}`, option_type: type, lot_size: 65, underlying: 'FINNIFTY', strike: 27000, instrument_token: 9100, expiry: '2026-10-27'}},
  risk_gate: {verdict: 'PASS', checks: []}});
const src = (items, observed) => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: {}, budget: {one_r: 6000},
  monitor: {version: 'v1', config: {}, alerts_policy: {enabled: false}, active: [], waiting: [], queue: {items, blocked: [], held: [], watch: []}, alerts: []},
  observed: {family_status: 'UNPROVEN', signals: observed}});

test('a FINNIFTY CE idea and a "NIFTY FIN SERVICE" PE engine signal are one underlying: both flagged CONFLICT', () => {
  const d = M.buildDesk(src([idea('27000', 'CE')], [{signal_id: 'o1', symbol: 'NIFTY FIN SERVICE', side: 'PE', state: 'RUNNING', triggered_at: iso(3)}]), {now: NOW});
  const q = d.byKey.get('q:27000'), o = d.reviewRows.find(r => r.kind === 'observed');   // T-1348: Review › Watching rows
  assert.ok(q && o, 'both rows built');
  assert.ok(q.flags.includes('CONFLICT') && o.flags.includes('CONFLICT'), `old map: "NIFTY FIN SERVICE" != FINNIFTY (${q.flags} / ${o.flags})`);
  assert.equal(q.conflict.underlying, 'FINNIFTY');
});
