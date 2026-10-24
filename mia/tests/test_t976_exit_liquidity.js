// T-976 (from T-973, IEX 107 PE on 16 Oct: 13 lots traded all day; the IDEA chimed with no liquidity facts). Every card
// shows its exit facts with their as-of (UNAVAILABLE with a reason); an open option leg shows its exit at the fresh best
// bid with the basis. Owner 22 Oct 2026 (docs/DECISIONS.md): a THIN option entry is no longer watch-only; it is an entry
// card approvable with a written reason (a gate BLOCK) that keeps its "hard to exit" line. SIMULATED fixtures, fixed clock.
const assert = require('node:assert/strict');
const path = require('node:path');
const {test} = require('node:test');
const DASH = path.join(__dirname, '../orchestrator/dashboard');
const M = require(path.join(DASH, 'desk-model.js'));
const FX = require(path.join(DASH, 'alerts-fx.js'));

const NOW = Date.parse('2026-10-16T05:25:00Z');   // Fri 16 Oct 2026 10:55 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:30']}, INDEX: {continuous: ['09:15', '15:30']}}, verified: true, new_alerts_allowed: true};
const contract = {tradingsymbol: 'IEX26OCT107PE', option_type: 'PE', lot_size: 4350, underlying: 'IEX', strike: 107, instrument_token: 7107, expiry: '2026-10-27'};
const facts = (over = {}) => [
  {key: 'bid', label: 'Best bid', value: 2.25, as_of: iso(0.3), state: 'OK'},
  {key: 'ask', label: 'Best ask', value: 2.33, as_of: iso(0.3), state: 'OK'},
  {key: 'spread_pct', label: 'Spread', value: 3.49, as_of: iso(0.3), state: 'OK'},
  {key: 'volume_lots', label: 'Day volume', value: 2, as_of: iso(0.3), state: 'OK'},
  {key: 'oi_lots', label: 'Open interest', value: 48, as_of: iso(0.3), state: 'OK'},
  {key: 'minutes_since_last_trade', label: 'Since the last trade', value: 10.5, as_of: iso(0.3), state: 'OK', last_trade_at: iso(10.8), ...over}];
const thinLine = 'hard to exit: spread 3.49% above maximum 2%; volume 2 lots below minimum 100; open interest 48 lots below minimum 500';
const card = (id, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: `SIM ${id}`, event_at: iso(1),
  payload: {symbol: 'IEX', event_type: 'IDEA', price: 2.8, idea_id: `i-${id}`, contract, detail: {stop: 2.35, targets: [3.1]}},
  risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 2.3, ask: 2.31, as_of: iso(0.3), lot_size: 4350, facts: facts()}, ...over});
const thinChecks = [{name: 'bid_ask_spread', status: 'FAIL'}, {name: 'option_volume', status: 'FAIL'}, {name: 'option_oi', status: 'FAIL'}];
const thinCard = card('THIN1', {hard_to_exit: {code: 'LIQUIDITY_THIN', line: thinLine},
  risk_gate: {verdict: 'BLOCK', checks: thinChecks, reasons: ['Bid-ask spread: spread 3.49% vs maximum 2%']},
  approval: {state: 'OVERRIDE', never: [], min_override_chars: 10},
  liquidity: {verdict: 'THIN', bid: 2.25, ask: 2.33, as_of: iso(0.3), lot_size: 4350, spread_pct: 3.49, volume_lots: 2, oi_lots: 48,
    reasons: ['spread 3.49% above maximum 2%'], limits: {max_spread_pct: 2, min_volume_lots: 100, min_oi_lots: 500}, facts: facts()}});
const GATE = {idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: ['fo_ban', 'quote_vs_levels', 'expiry', 'market_session']}};
const src = (queue, active = [], limits = {}) => ({session: {mode: 'LIVE', calendar_verified: true, schedule}, limits, budget: {},
  monitor: {version: 'v1', view: 'desk', config: {}, alerts_policy: {enabled: false}, active, waiting: [], alerts: [],
    queue: {items: [], blocked: [], held: [], watch: [], ...queue}}});

test('a THIN card is an entry under Take with care, approvable with a written reason, with the hard-to-exit warning', () => {
  const d = M.buildDesk(src({blocked: [thinCard]}, [], GATE), {now: NOW});
  const row = d.byKey.get('q:THIN1');
  assert.ok(row);
  assert.equal(row.chip.text, 'GATE BLOCK');
  assert.equal(row.lane, 'approve');
  assert.equal(row.approvable, true);
  assert.equal(row.approval.mode, 'override');
  assert.ok(row.flags.includes('HARD TO EXIT'));
  assert.equal(row.hardToExit, thinLine, 'old code read item.watch_only only (the server sent THIN cards in queue.watch_only)');
  assert.match(row.approval.reason, /^Approve needs a reason: hard to exit \(/);   // T-1580: plain words first
  assert.match(row.approval.reason, /Hard to exit: spread 3\.49% above maximum 2%.*exits may not fill at the last price.*Write at least 10 characters/);
  assert.equal(M.sectionOf(row), 'care', 'T-1580: listed under Take with care');
  const steps = M.caseSteps(row, src({blocked: [thinCard]}, [], GATE), {now: NOW});
  const ev = JSON.stringify(steps.find(s => s.id === 'evidence'));
  assert.match(ev, /Hard to exit/);
  assert.doesNotMatch(ev, /Watch only/);
  assert.match(ev, /Exit bid.*2\.25 · as of 10:54/);
  assert.match(ev, /Last trade.*11 min ago at 10:44 · as of 10:54/);
  assert.match(JSON.stringify(steps.find(s => s.id === 'decision')), /Hard to exit: spread/);
});

test('a NO_QUOTE card stays BLOCKED with no override; an OK card carries no hard-to-exit flag', () => {
  const noQuote = card('NQ0', {blocked_by: ['LIQUIDITY_NO_QUOTE'], liquidity: {verdict: 'NO_QUOTE', reasons: ['no live quote']}});
  const d = M.buildDesk(src({items: [noQuote, card('OK0')]}, [], GATE), {now: NOW});
  const nq = d.byKey.get('q:NQ0');
  assert.equal(nq.chip.text, 'BLOCKED');
  assert.equal(nq.approvable, false);
  assert.match(nq.approval.reason, /No usable live quote: no live quote\. No override\./);
  const ok = d.byKey.get('q:OK0');
  assert.ok(!ok.flags.includes('HARD TO EXIT') && !ok.hardToExit);
});

test('missing exit facts read UNAVAILABLE with the server reason', () => {
  const lines = M.exitFactLines([{key: 'minutes_since_last_trade', label: 'Since the last trade', value: null, state: 'UNAVAILABLE', reason: 'the quote (source KITE_WS_LIVE) carries no last-trade time'}]);
  assert.deepEqual(lines, [{label: 'Last trade', full: 'Since the last trade', text: 'UNAVAILABLE: the quote (source KITE_WS_LIVE) carries no last-trade time', tone: 'act'}]);
});

test('a gate-BLOCK THIN card without the server entry_alert never chimes; a NO_QUOTE card waits for its quote; an OK card chimes once', () => {
  const state = {};
  FX.newIdeaIds([], state);   // the first payload primes
  assert.deepEqual(FX.newIdeaIds([thinCard], state), [], 'a BLOCK row chimes only with hard_to_exit.entry_alert (T-1334)');
  const noQuote = card('NQ1', {blocked_by: ['LIQUIDITY_NO_QUOTE'], liquidity: {verdict: 'NO_QUOTE', reasons: ['Insight is still fetching this quote from Kite (next read)']}});
  assert.deepEqual(FX.newIdeaIds([noQuote], state), [], 'no chime before a quote judges the contract');
  assert.deepEqual(FX.newIdeaIds([{...noQuote, blocked_by: [], liquidity: {verdict: 'OK'}}], state), ['NQ1'], 'it chimes once a quote reads OK');
  assert.deepEqual(FX.newIdeaIds([card('OK1')], state), ['OK1']);
  assert.deepEqual(FX.newIdeaIds([card('OK1')], state), []);
});

test('a reload never chimes a NO_QUOTE card that was already listed', () => {
  const state = {};
  const noQuote = card('NQ2', {liquidity: {verdict: 'NO_QUOTE', reasons: ['no live quote']}});
  FX.newIdeaIds([noQuote], state);   // priming payload
  assert.deepEqual(FX.newIdeaIds([{...noQuote, liquidity: {verdict: 'OK'}}], state), []);
});

test('an open option leg shows its exit at the fresh best bid with the basis, else the LTP labelled with why', () => {
  const pos = {key: 'pI', position_id: 'pI', tradingsymbol: 'IEX26OCT107PE', name: 'SIM IEX OCT 107 PE', exchange: 'NFO', side: 'BUY', quantity: 4350, lots: 1, lot_size: 4350,
    avg_price: 2.31, ltp: 2.05, quote_age_seconds: 5, opened_at: iso(90), status: 'OPEN', stop: 1.8, current_stop: 1.8, targets: [3.1],
    exit_value: {basis: 'BEST_BID', price: 1.99, ltp: 2.05, side: 'bid', as_of: iso(0.5), value: 8656.5, vs_ltp: -0.06},
    exit_liquidity: {facts: facts()}};
  const d = M.buildDesk(src({}, [pos]), {now: NOW});
  const row = d.byKey.get('pos:pI');
  assert.match(row.sub, /LTP ₹?2\.05 · exit bid ₹?1\.99/, `old code showed only the LTP: ${row.sub}`);
  const risk = JSON.stringify(M.caseSteps(row, src({}, [pos]), {now: NOW}).find(s => s.id === 'risk'));
  assert.match(risk, /Exit value.*best bid 1\.99 · LTP 2\.05 · as of 10:54/);
  assert.match(risk, /Exit volume.*2 lots/);
  assert.equal(M.exitValueText({basis: 'LTP', price: 2.05, side: 'bid', reason: 'best bid unavailable: the quote is 180s old (limit 60s)'}),
    'LTP 2.05 · best bid UNAVAILABLE: the quote is 180s old (limit 60s)');
});
