// T-606 (user 9 Oct ~18:35), superseded in part by T-612 (user 9 Oct ~20:05, Q1-Q8): "closed trades and today's plan should also move to right, and the list place remains
// dedicated to Approval and Pending ideas". SIMULATED fixtures only: never market, account or approval evidence.
// Pure model tests (no DOM) plus source checks of desk-v2.js / desk-v2.css; the browser layout is in tests/e2e/desk-v2-cases.cjs (run by the desk-v2-*-ui.cjs parts).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(dash, 'desk-model.js'));
const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
const css = fs.readFileSync(path.join(dash, 'desk-v2.css'), 'utf8');

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const contract = sym => ({tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 25200, instrument_token: 9100, expiry: '2026-10-27'});
const idea = id => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(5), message: 'SIMULATED',
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', idea_id: `i-${id}`, contract: contract(`NIFTY26OCT${id}CE`), detail: {stop: 80, targets: [130]}}, risk_gate: {verdict: 'PASS', checks: []}});
const pos = key => ({key, position_id: key, name: `SIM ${key}`, tradingsymbol: `NIFTY26O13${key}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lots: 1,
  avg_price: 100, ltp: 110, pnl: 650, stop: 90, current_stop: 90, targets: [130], opened_at: iso(30), quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD'}, alerts: []});
const desk = () => M.buildDesk({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: {},
  monitor: {version: 'v1', config: {}, alerts_policy: {enabled: false}, active: [pos('25100'), pos('25150')],
    waiting: [{key: 'w1', idea_id: 'i-w1', tradingsymbol: 'NIFTY26OCT25300CE', approved_at: iso(10)}],
    queue: {items: [idea('25000'), idea('25050')], blocked: [], held: [], watch: []},
    closed_today: {items: [{key: 'x1', name: 'SIM CLOSED', tradingsymbol: 'X', closed_at: iso(60), avg_price: 100, exit_price: 90, pnl: -650}]}},
  plan: {as_of: iso(120), status: 'READY', plan: {}},
  observed: {signals: [{signal_id: 'o1', symbol: 'NIFTY', side: 'CE', state: 'RUNNING', triggered_at: iso(40)}]}}, {now: NOW});

test("T-846 columns (owner 16 Oct, supersede T-606 / T-612): ONE list = To approve, Approved · waiting, Active, Watching, Ended today; no right lanes", () => {
  assert.deepEqual([...M.COLUMNS.left], ['active', 'approve', 'hardexit', 'waiting', 'watching', 'ended']);   // T-1341
  assert.deepEqual([...M.COLUMNS.right], []);
  assert.deepEqual([...M.COLUMNS.rightEnd], []);
  assert.deepEqual([...M.FOLDABLE_LANES], ['hardexit', 'watching', 'ended'], 'Hard to exit, Watching and Ended today fold');
  assert.deepEqual([...M.FOLDED_BY_DEFAULT], ['hardexit', 'ended'], 'Hard to exit (T-1341) and Ended today (expert 2.2) start folded');
  const all = [...M.COLUMNS.left, ...M.COLUMNS.right, ...M.COLUMNS.rightEnd].sort();
  assert.deepEqual(all, M.LANES.map(l => l.id).sort(), 'every lane has exactly one place');
});

test('laneOrder: wide desk -> the one list in lifecycle order (T-846); stacked / phone -> LANES order', () => {
  assert.deepEqual(M.laneOrder(true), ['active', 'approve', 'hardexit', 'waiting', 'watching', 'ended']);
  assert.deepEqual(M.laneOrder(false), M.LANES.map(l => l.id));
});

test('parseTabPrefs keeps the right column scroll per tab (My trades moved there); a bad value is 0', () => {
  const p = M.parseTabPrefs(JSON.stringify({tab: 'equity', per: {equity: {sel: 'q:S1', scroll: 10, rscroll: 240}, optbuy: {rscroll: -3}}}));
  assert.equal(p.per.equity.rscroll, 240); assert.equal(p.per.optbuy.rscroll, 0); assert.equal(p.per.all.rscroll, 0);
});

test('j / k follow the display order: the left lifecycle lanes, then the right column; never wraps', () => {
  const d = desk();
  const order = M.laneOrder(true);
  const flat = M.lanesInOrder(d, order).flatMap(l => l.rows).map(r => r.key);
  // owner 18 Oct (approve-to-track U-3): My trades first, then to decide, then waiting for your buy
  assert.ok(flat.indexOf('pos:25100') < flat.indexOf('q:25000') && flat.indexOf('q:25000') < flat.indexOf('wait:w1'), `My trades, then to decide, then waiting ${flat}`);
  assert.ok(flat.indexOf('pos:25150') < flat.indexOf('plan:today'), `Active before Today's plan ${flat}`);
  assert.ok(!flat.some(k => /^closed:|^grp:/.test(k)), 'no closed row, no fold row');
  const walk = [flat[0]];
  for (let i = 1; i < flat.length + 2; i += 1) walk.push(M.neighbour(d, walk[walk.length - 1], 1, order));
  assert.deepEqual(walk.slice(0, flat.length), flat);
  assert.equal(walk[walk.length - 1], flat[flat.length - 1], 'never wraps at the end');
  assert.equal(M.neighbour(d, flat[0], -1, order), flat[0], 'never wraps at the start');
});

test('source: desk-v2.js places the lanes by column, folds with a remembered state (Ended today folded by default), keys use the display order', () => {
  assert.match(v2, /rightCol\.append\(topBox, rail, rightLanes, watchPanel, rightEnd\)/, 'right column top to bottom: context + banners, alert lines, Watching, watchlist cards last');
  assert.match(v2, /\[\[list, M\.COLUMNS\.left\], \[rightLanes, M\.COLUMNS\.right\], \[rightEnd, M\.COLUMNS\.rightEnd\]\]/);
  assert.match(v2, /try \{ localStorage\.setItem\(FOLD_PREF, JSON\.stringify\(ui\.folds\)\); \} catch/);
  assert.match(v2, /M\.FOLDED_BY_DEFAULT\.includes\(id\)/);
  assert.match(v2, /M\.neighbour\(deskModel, ui\.selected, 1, navOrder\(\)\)/);
  assert.match(v2, /M\.lanesInOrder\(deskModel, navOrder\(\)\)\[Number\(k\) - 1\]/);
  assert.match(css, /#desk-v2\.dv-3col > \.dv-right > \.dw-panel \{ order: 3;/);
  assert.match(css, /#desk-v2\.dv-3col > \.dv-right > \.dv-rlanes:not\(\.dv-rend\) \{ order: 2; \}/);
  // owner 19 Oct: a folded lane hides everything but its head and the Ended results line
  assert.match(css, /#desk-v2\.dv-3col \.dv-lane\[data-folded="1"\] > :not\(\.dv-lanehead\):not\(\.dv-lanesum\) \{ display: none; \}/);
});

test('source: the wide desk idea list follows the Personal Trades list width at laptop sizes', () => {
  assert.match(css, /#desk-v2\.dv-3col\s*\{[^}]*--dv-listw:\s*clamp\(320px,\s*28vw,\s*440px\)/s,
    'the list scales with the viewport and stays capped to preserve the case file');
});
