// T-603 (user 9 Oct ~18:40 / ~18:50): desk tabs Option buying / Option selling / Equity (+ Other, All) from a tab registry.
// SIMULATED fixtures only: never market, account or approval evidence. Pure model tests (no DOM) plus source checks.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(dash, 'desk-model.js'));
const W = require(path.join(dash, 'desk-watch.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const contract = (sym, type) => ({tradingsymbol: sym, option_type: type, lot_size: 65, underlying: 'NIFTY', strike: 25200, instrument_token: 9100, expiry: '2026-10-27'});
const optIdea = (id, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(5), message: 'SIMULATED',
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', idea_id: `i-${id}`, side: 'SELL', contract: contract(`NIFTY26OCT${id}PE`, 'PE'), detail: {stop: 80, targets: [130]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const stockIdea = (id, side) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', title: id, event_at: iso(4), message: 'SIMULATED',
  payload: {symbol: `SIM${id}`, event_type: 'NEW_IDEA', idea_id: `i-${id}`, side, kind: 'EQUITY', entry: 100, detail: {stop: 95, targets: [110]}}, risk_gate: {verdict: 'PASS', checks: []}});
const sellIdea = id => optIdea(id, {category: 'OPTION_SELL_IDEA', payload: {...optIdea(id).payload, kind: 'OPTION_SELL', position: 'SHORT'}});
const pos = (key, over = {}) => ({key, position_id: key, name: `SIM ${key}`, tradingsymbol: `NIFTY26O13${key}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lots: 1,
  avg_price: 100, ltp: 110, pnl: 650, stop: 90, current_stop: 90, targets: [130], opened_at: iso(30), quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD'}, alerts: [], ...over});
const src = (over = {}) => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits: {idea_gate: {mode: 'enforce', min_override_chars: 10}},
  monitor: {version: 'v1', config: {}, alerts_policy: {enabled: false},
    active: [pos('25100'), pos('SHORT1', {tradingsymbol: 'NIFTY26O1325500CE', quantity: -65, side: 'SELL'}), pos('INFY', {tradingsymbol: 'INFY', exchange: 'NSE', kind: 'EQUITY', quantity: 10}),
      pos('FUT1', {tradingsymbol: 'NIFTY26OCTFUT', kind: 'FUTURE', quantity: 75})],
    waiting: [],
    queue: {items: [optIdea('25000'), stockIdea('S1', 'BUY'), stockIdea('S2', 'SELL')], blocked: [], held: [], watch: []},
    alerts: [{event_id: 'al-crit', event_at: iso(1), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'INFY', tradingsymbol: 'INFY'}]},
  picks: {picks: [{slot: 1, symbol: 'SBIN', side: 'BUY', status: 'WATCHING'}]},
  observed: {signals: [{signal_id: 'o1', symbol: 'NIFTY', side: 'CE', state: 'RUNNING', triggered_at: iso(40)}]},
  // T-811: the desk lists only TODAY's watching ideas (e384c9e3), so each fixture idea carries today's first event.
  ideas: [{idea_id: 'ia', status: 'APPROACHING', kind: 'OPTION', symbol: 'NIFTY', contract: {tradingsymbol: 'NIFTY26OCT25200CE'}, events: [{type: 'APPROACHING', at: iso(10)}]},
    {idea_id: 'ib', status: 'WATCHLIST', kind: 'EQUITY', symbol: 'TCS', events: [{type: 'WATCHLIST', at: iso(20)}]}],
  ...over});
const keysOf = d => d.lanes.flatMap(l => l.rows).filter(r => r.kind !== 'closedGroup').map(r => r.key).sort();

test('registry: ordered tabs with id, label, classifier; Other and All always exist; Option buying is the default', () => {
  assert.deepEqual(M.TAB_IDS, ['optbuy', 'optsell', 'equity', 'other', 'all']);
  assert.equal(M.DEFAULT_TAB, 'optbuy');
  for (const t of M.DESK_TABS) assert.ok(t.id && t.label && Number.isFinite(t.order) && typeof t.claims === 'function', t.id);
  assert.deepEqual(M.DESK_TABS.map(t => t.label), ['Option buying', 'Option selling', 'Equity']);
});

test('classification: option ideas (CE and bearish PE alike) -> Option buying; cash ideas BUY and SELL -> Equity; marked short options -> Option selling', () => {
  const d = M.buildDesk(src({monitor: {...src().monitor, queue: {items: [optIdea('25000'), stockIdea('S1', 'BUY'), stockIdea('S2', 'SELL'), sellIdea('SELL1')], blocked: [], held: [], watch: []}}}), {now: NOW});
  const tab = k => d.byKey.get(k).tab;
  assert.equal(tab('q:25000'), 'optbuy', 'a PE idea with side SELL is a long put (T-049), never option selling');
  assert.equal(tab('q:S1'), 'equity'); assert.equal(tab('q:S2'), 'equity');
  assert.equal(tab('q:SELL1'), 'optsell', 'explicit selling marker');
  assert.equal(tab('pos:25100'), 'optbuy'); assert.equal(tab('pos:SHORT1'), 'optsell', 'a short option position (quantity < 0)');
  assert.equal(tab('pos:INFY'), 'equity'); assert.equal(tab('pos:FUT1'), 'other', 'futures: no tab claims them, so Other');
  assert.equal(tab('pick:1'), 'equity'); assert.equal(tab('obs:o1'), 'optbuy');
  assert.equal(tab('appr:ia'), 'optbuy'); assert.equal(tab('appr:ib'), 'equity');
  // the inbox/monitor list rows carry what the classifier reads (T-566 kept category, segment and payload.contract / kind)
  assert.equal(M.tabOf({kind: 'idea', src: {category: 'OPTION_IDEA', segment: 'FNO', payload: {}}}), 'optbuy');
  assert.equal(M.tabOf({kind: 'decided', src: {category: 'STOCK_IDEA', segment: 'STOCK', payload: {}}}), 'equity');
  assert.equal(M.tabOf({kind: 'idea', src: {payload: {}}}), 'other', 'nothing known: Other, never dropped');
});

test('watchlist cards: option / index plan cards -> Option buying, cash stock cards -> Equity', () => {
  assert.equal(M.tabOfCard({contract: 'SIM NIFTY OCT 25100 CE', side: 'CE', stage: 'PENDING'}), 'optbuy');
  assert.equal(M.tabOfCard({stage: 'PLAN', side: 'CE', contract: null}), 'optbuy');
  assert.equal(M.tabOfCard({stage: 'WATCHLIST', symbol: 'TCS', underlying: {kind: 'stock'}}), 'equity');
  assert.equal(M.tabOfCard({stage: 'WATCHLIST', symbol: 'TCS', segment: 'STOCK'}), 'equity');
  assert.equal(M.tabOfCard({contract: 'SIM NIFTY OCT 25500 CE', side: 'CE', position: 'SHORT'}), 'optsell');
});

test('each tab lists only its rows; My trades follows the tab unless "all"; hidden rows are counted', () => {
  const d0 = M.buildDesk(src(), {now: NOW});
  const buy = M.buildDesk(src(), {now: NOW, tab: 'optbuy'}), eq = M.buildDesk(src(), {now: NOW, tab: 'equity'}), sell = M.buildDesk(src(), {now: NOW, tab: 'optsell'});
  const other = M.buildDesk(src(), {now: NOW, tab: 'other'}), all = M.buildDesk(src(), {now: NOW, tab: 'all'});
  assert.ok(buy.lanes.flatMap(l => l.rows).every(r => r.kind === 'closedGroup' || r.tab === 'optbuy'), 'Option buying: option rows only');
  assert.ok(eq.lanes.flatMap(l => l.rows).every(r => r.kind === 'closedGroup' || r.tab === 'equity'), 'Equity: cash rows only');
  assert.deepEqual(eq.lanes.find(l => l.id === 'approve').rows.map(r => r.key).sort(), ['q:S1', 'q:S2']);
  assert.deepEqual(buy.lanes.find(l => l.id === 'approve').rows.map(r => r.key), ['q:25000']);
  assert.deepEqual(sell.lanes.find(l => l.id === 'active').rows.map(r => r.key), ['pos:SHORT1']);
  assert.match(sell.lanes.find(l => l.id === 'approve').empty, /^No option-selling ideas yet/);
  assert.deepEqual(other.lanes.find(l => l.id === 'active').rows.map(r => r.key), ['pos:FUT1']);
  // every row is on exactly one tab: the tabs together are the whole desk (nothing hidden)
  const union = [buy, sell, eq, other].flatMap(keysOf).sort();
  assert.deepEqual(union, keysOf(d0)); assert.deepEqual(keysOf(all), keysOf(d0));
  assert.equal(buy.lanes.find(l => l.id === 'approve').segHidden, 2);
  assert.equal(buy.lanes.find(l => l.id === 'approve').segOther, 'other tabs');
  const mineAll = M.buildDesk(src(), {now: NOW, tab: 'equity', mineAll: true});
  assert.equal(mineAll.lanes.find(l => l.id === 'active').rows.length, 4, 'My trades "all": every open trade on the Equity tab');
  assert.deepEqual(mineAll.lanes.find(l => l.id === 'approve').rows.map(r => r.key).sort(), ['q:S1', 'q:S2'], '"all" is My trades only');
});

test('badges count each tab (To approve + open alerts) and the critical banner stays desk-wide', () => {
  const d = M.buildDesk(src(), {now: NOW, tab: 'optbuy'});
  assert.equal(d.tabs.optbuy.count, 1, 'q:25000');
  assert.equal(d.tabs.equity.count, 3, 'q:S1 + q:S2 + the INFY row with an open CRITICAL alert');
  assert.equal(d.tabs.equity.approve, 2); assert.equal(d.tabs.equity.alerts, 1);
  assert.equal(d.tabs.optsell.count, 0); assert.equal(d.tabs.other.count, 0);
  assert.equal(d.tabs.all.count, 4);
  assert.deepEqual(d.tabs.equity.keys.sort(), ['pos:INFY', 'q:S1', 'q:S2']);
  assert.deepEqual(d.criticalRows.map(r => r.key), ['pos:INFY'], 'CRITICAL on an Equity trade still reaches the banner on the Option buying tab');
  assert.notEqual(M.defaultSelection(d), 'pos:INFY', 'a row of another tab is not auto-selected');
  const acked = M.buildDesk(src(), {now: NOW, tab: 'optbuy', isAcked: () => true});
  assert.equal(acked.tabs.equity.count, 2, 'an acknowledged alert no longer counts');
});

test('remembered tab: parseTabPrefs keeps a known tab and per-tab selection / scroll; anything else is the default', () => {
  const p = M.parseTabPrefs(JSON.stringify({tab: 'equity', per: {equity: {sel: 'q:S1', scroll: 320}, optbuy: {sel: 'pos:25100', scroll: -5}}, mineAll: true}));
  assert.equal(p.tab, 'equity'); assert.equal(p.per.equity.sel, 'q:S1'); assert.equal(p.per.equity.scroll, 320);
  assert.equal(p.per.optbuy.scroll, 0, 'a negative scroll is not kept'); assert.equal(p.mineAll, true);
  for (const bad of [null, '', '{', '{"tab":"nope"}', 42]) { const q = M.parseTabPrefs(bad); assert.equal(q.tab, 'optbuy'); assert.equal(q.mineAll, false); assert.equal(q.per.equity.sel, null); }
});

test('units: option rows say premium, cash rows say price; equity watch cards show the stock price, never a premium', () => {
  const d = M.buildDesk(src(), {now: NOW});
  assert.equal(M.unitOf(d.byKey.get('q:25000')), 'option premium ₹');
  assert.equal(M.unitOf(d.byKey.get('q:S1')), 'stock price ₹');
  const card = {key: 'wl:tcs', stage: 'WATCHLIST', symbol: 'TCS', contract: null, side: 'BUY', underlying: {symbol: 'TCS', kind: 'stock', value: 4012.5, age_seconds: 2},
    levels: {stop: 3980, target1: 4080, unit: 'price', invalidation: 3950, invalidation_unit: 'stock'}};
  const v = W.valuesView(card);
  assert.equal(v.equity, true); assert.equal(v.prem, null); assert.match(v.und, /^TCS stock price ₹4,012\.50/);
  assert.equal(v.levels.head, 'Levels · price ₹'); assert.equal(v.stopLabel, 'SL price');
  const opt = W.valuesView({key: 'wl:o', stage: 'PENDING', symbol: 'NIFTY', contract: 'SIM NIFTY OCT 25100 CE', side: 'CE', underlying: {symbol: 'NIFTY', kind: 'index', value: 25184.3},
    premium: {label: 'SIM NIFTY OCT 25100 CE', value: 117}, levels: {stop: 96.5, target1: 150, unit: 'premium'}});
  assert.equal(opt.equity, false); assert.match(opt.prem, /premium ₹117\.00/); assert.match(opt.und, /^NIFTY \(index\)/); assert.equal(opt.levels.head, 'Levels · premium ₹');
});

test('desk-v2 wiring: the F&O / Stocks chips are gone, tabs remembered in try/catch, [ ] switch tabs, pulse respects reduced motion', () => {
  const v2 = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8'), css = fs.readFileSync(path.join(dash, 'desk-v2.css'), 'utf8');
  assert.doesNotMatch(v2, /\['FNO', 'F&O'\], \['STOCK', 'Stocks'\]/);
  assert.match(v2, /try \{ localStorage\.setItem\(TAB_PREF/);
  assert.match(v2, /try \{ return localStorage\.getItem\(TAB_PREF\); \} catch \{ return null; \}/);
  assert.match(v2, /k === '\[' \|\| k === '\]'/);
  for (const k of ["k === 'j'", "k === 'a'", "k === 's'", "k === 'c'", "k === 't'", "k === '?'"]) assert.ok(v2.includes(k), `existing key kept: ${k}`);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\) \{ \.dv-dtab\.is-pulse \.dv-dbadge \{ animation: none; \} \}/);
  assert.match(css, /animation: dv-tabpulse [^;]* 1;/, 'the badge pulses once');
});

test('a cash stock idea has no "Premium now" evidence line; an option idea keeps it', () => {
  const d = M.buildDesk(src(), {now: NOW});
  const ev = key => (M.caseSteps(d.byKey.get(key), src(), {now: NOW}).find(s => s.id === 'evidence') || {lines: []}).lines.map(l => l.k);
  assert.ok(!ev('q:S1').includes('Premium now'), 'equity: no premium line');
  assert.ok(ev('q:25000').includes('Premium now'), 'option: premium line kept');
});
