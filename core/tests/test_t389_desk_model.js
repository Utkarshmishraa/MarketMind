// T-389.2 / T-389.3 / T-389.11 and the trader-review must-fixes 2, 3, 4, 8, 10 (docs/reviews/2026-10/ux-T-389-trader-review.md).
// SIMULATED fixtures only: never market, account or approval evidence. Pure model tests (no DOM).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../web/lib/desk-logic');
const F = require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));
const R = require(path.join(dash, 'desk-rows.js'));
const {trackerPriceWord} = require(path.join(__dirname, '../web/lib/position-price-word.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}, CM_CAS: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const session = (over = {}) => ({mode: 'LIVE', label: 'In session', calendar_verified: true, closes_in_seconds: 4 * 3600, schedule, ...over});
const budget = {one_r: 6000, risk_pct: 2, equity: 300000, live_cash: 285000, daily_limit_r: 3, daily_budget_rupees: 18000, max_capital_per_trade_rupees: 12000, max_capital_per_trade_pct: 4, confirmed: true};
const contract = (sym, type, extra = {}) => ({tradingsymbol: sym, option_type: type, lot_size: 65, underlying: 'NIFTY', strike: 25200, instrument_token: 9100, ...extra});
const qItem = (id, minAgo, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: id, event_at: iso(minAgo), message: 'SIMULATED',
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: contract(`NIFTY26O13${id}CE`, 'CE', {display_name: 'NIFTY 13th w OCT 25200 CE', expiry: '2026-10-13'}),
    detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED reason']}}, risk_gate: {verdict: 'PASS', checks: [{name: 'premium_chase', status: 'PASS', limit: 10, unit: 'percent'}]},
  desk_action: 'TAKE', why_take: 'Backtest +₹420/lot after costs · Risk checks pass', risk_1_lot: {rupees: 1300, text: 'Risk 1 lot: ₹1,300 (costs and slippage in)'}, ready_since: iso(minAgo), ...over});
const pos = (key, minAgo, over = {}) => ({key, position_id: key, name: `NIFTY 13th w OCT ${key} CE`, tradingsymbol: `NIFTY26O13${key}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY',
  underlying: 'NIFTY', quantity: 65, lots: 1, lot_size: 65, avg_price: 100, ltp: 110, pnl: 650, stop: 90, current_stop: 90, targets: [130], opened_at: iso(minAgo),
  quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD'}, pnl_basis: 'FILLS_FIFO_V1', alerts: [], ...over, ...withLevels(over)});
// T-1529: the Tracker always sends level_sources (personal_trades.py: mia = the row's current stop and its targets)
function withLevels(over) {
  if ('level_sources' in over) return {};
  const stop = 'current_stop' in over ? over.current_stop : 'stop' in over ? over.stop : 90;
  return {level_sources: {mia: {source: 'MIA_RULE', stop, targets: over.targets || [130]}}};
}
function monitor(over = {}) {
  return {version: 'v1', config: {poll_seconds: 15, quote_stale_seconds: 120, closed_linger_seconds: 0},
    active: [pos('25100', 90), pos('25200', 30)], waiting: [{key: 'w1', link_id: 'L1', idea_id: 'i-w1', tradingsymbol: 'NIFTY26O1325300CE', approved_at: iso(20), lapse_at: iso(-30), idea: {name: 'NIFTY 13th w OCT 25300 CE', entry: 90, stop: 70}}],
    queue: {items: [qItem('A', 5), qItem('B', 15)], blocked: [qItem('C', 10, {blocked_by: ['LIQUIDITY_THIN'], liquidity: {verdict: 'THIN', reasons: ['spread wide']}, desk_action: 'WATCH', watch_reason: 'Spread too wide: 2.4 % (max 2 %)'})],
      held: [qItem('H', 12, {desk_action: 'WATCH', watch_reason: 'Backtest held it: negative expectancy', payload: {...qItem('H', 12).payload, backtest_hold: {code: 'NEG_EXPECTANCY', reason: 'negative expectancy'}}})], watch: [
        {event_id: 'W1', category: 'INDEX_PLAN', status: 'PENDING_APPROVAL', event_at: iso(200), payload: {symbol: 'NIFTY', event_type: 'WATCHLIST', bullish_above: 25300, bearish_below: 25000}}]},
    alerts: [{event_id: 'al1', event_at: iso(1), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: '25100', tradingsymbol: 'NIFTY26O1325100CE'},
      {event_id: 'al2', event_at: iso(2), event_type: 'TARGET_1_HIT', tier: 'action', category: 'PERSONAL_TRADE', position_id: '25200', tradingsymbol: 'NIFTY26O1325200CE'}],
    alerts_policy: {enabled: true, group_window_seconds: 300, queue_visible_max: 7, quiet_from: '2026-10-13T09:15:00+05:30', quiet_until: '2026-10-13T09:30:00+05:30'},
    closed_today: {count: 1, day: {realised: -1200, unrealised: 1300, basis: 'FILLS_FIFO_V1', entries_today: 4}, items: [{key: 'x1', name: 'NIFTY 13th w OCT 25000 PE', tradingsymbol: 'NIFTY26O1325000PE', closed_at: iso(7), avg_price: 120, exit_price: 101.5, pnl: -1200}]},
    ...over};
}
const src = (over = {}) => ({monitor: monitor(), budget, session: session(), limits: {idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: ['fo_ban', 'expiry']}},
  picks: {picks: [{slot: 2, symbol: 'LT', side: 'BUY', status: 'WATCHING', trigger: {kind: '20D_HIGH', level: 3625.5}, levels: {entry: 3626, stop: 3590, targets: [3680]}},
    {slot: 1, symbol: 'SBIN', side: 'BUY', status: 'WATCHING', trigger: {kind: '20D_HIGH', level: 880}, levels: {entry: 881, stop: 870, targets: [900]}}]},
  observed: {family_status: 'UNPROVEN', signals: [{signal_id: 'o1', symbol: 'NIFTY', side: 'CE', state: 'RUNNING', triggered_at: iso(40), entry: 25150}]},
  plan: {session: '2026-10-13', as_of: iso(180), backdrop: {indices: {NIFTY: {spot: 25184}}, regime: {canonical: 'TREND_UP'}}, checklist: []}, ...over});
const laneKeys = desk => Object.fromEntries(desk.lanes.map(l => [l.id, l.rows.map(r => r.key)]));

test('sections (T-2111, T-2507 B2): Ready (server TAKE only), Being tested on paper, then the folded Done today; no trades lane', () => {
  const desk = M.buildDesk(src(), {now: NOW});
  assert.deepEqual(desk.lanes.map(l => l.id), ['decide', 'watch', 'done']);   // old code: My trades first
  const k = laneKeys(desk);
  // T-2507 B2: your open trades are Trades' (the Charts rail still lists them from the shared row model, newest first)
  assert.deepEqual(R.buildDesk(src(), {now: NOW}).lanes.find(l => l.id === 'active').rows.map(r => r.key), ['pos:25200', 'pos:25100']);
  assert.ok(!desk.rows.some(r => r.kind === 'position') && !desk.byKey.has('pos:25100'), 'no trade row to select on the Desk');
  // every lane newest trigger time first; the BLOCKED card, the held card and the plan levels are Being tested on paper, and
  // so is the idea you approved that waits for your entry (no server TAKE verdict: fails closed)
  assert.deepEqual(k.decide, ['q:A', 'q:B']);
  assert.deepEqual(k.watch.filter(x => x !== 'wait:w1'), ['q:C', 'q:H', 'watch:W1']);
  assert.ok(k.watch.includes('wait:w1'), JSON.stringify(k.watch));
  assert.deepEqual(desk.reviewRows.map(r => r.key), ['pick:1', 'pick:2', 'obs:o1'], 'picks, observed: Review › Watching');
  // T-2486 (owner 30 Oct): Today's plan left the Desk (it is the Dashboard's) - a plan read builds no Desk row
  assert.ok(![...desk.rows, ...desk.reviewRows].some(r => r.kind === 'plan'), 'no plan row on the Desk');
  assert.deepEqual(desk.closedRows.map(r => r.key), ['closed:x1|' + iso(7)], 'the closed leg is kept for Review only');
  assert.equal(new Set(desk.rows.map(r => r.key)).size, desk.rows.length, 'one row per subject');
  // the stop alert on your trade stays CRITICAL (tab title) and its focus opens that trade on Trades, never a Desk copy
  assert.deepEqual(desk.critical.map(c => c.key), ['pos:25100']);
  assert.deepEqual(desk.criticalRows, []);
  assert.equal(M.tradeFocusHref(M.focusTarget(desk, 'latest', () => false)), '/personal-trades?trade=25100');
  assert.equal(M.tradeFocusHref(M.focusTarget(desk, 'A', () => false)), null, 'an idea alert stays on the Desk');
  assert.deepEqual(desk.loose, [], 'a trade alert is never on the "not on a row" line');
  assert.equal(M.defaultSelection(desk), 'q:A');                        // the first Desk row
});

test('ordering is stable across polls: P&L, verdict, alerts and server order never reorder; a WATCH verdict moves the card to Watch only', () => {
  const first = laneKeys(M.buildDesk(src(), {now: NOW}));
  const m = monitor();
  m.active.reverse().forEach(r => { r.pnl = -r.pnl * 3; r.verdict = {action: 'EXIT'}; r.ltp = 81; });
  m.queue.items.reverse();
  m.alerts.push({event_id: 'al3', event_at: iso(0), event_type: 'STOP_NEAR', tier: 'action', position_id: '25200'});
  m.version = 'v2';
  const second = laneKeys(M.buildDesk(src({monitor: m}), {now: NOW + 15000}));
  assert.deepEqual(second, first);
  // T-2111: the server's WATCH verdict moves the card to Watch only (the others keep their order)
  const blocked = monitor(); const moved = blocked.queue.items[0];
  Object.assign(moved, {desk_action: 'WATCH', watch_reason: 'Risk check fails: x', risk_gate: {verdict: 'BLOCK', checks: [{name: 'risk_reward', status: 'FAIL'}], reasons: ['x']}});
  const third = laneKeys(M.buildDesk(src({monitor: blocked}), {now: NOW + 15000}));
  const key = `q:${moved.event_id}`;
  assert.ok(third.watch.includes(key), JSON.stringify(third));
  assert.deepEqual(third.decide, first.decide.filter(k => k !== key));
  // acknowledging recolours in place, it does not move a row
  const acked = M.buildDesk(src(), {now: NOW, isAcked: g => g.id === 'al1'});
  assert.deepEqual(laneKeys(acked), first);
  assert.deepEqual(acked.critical, []);
});

test('no Approve on watch, pick, observed, TEST, BLOCKED or HELD rows', () => {
  const s = src();
  const desk = M.buildDesk(s, {now: NOW});
  const approveActs = row => M.caseSteps(row, s, {now: NOW})[4].actions.filter(a => ['approve', 'override', 'reject'].includes(a.id));
  for (const key of ['watch:W1', 'pick:1', 'pick:2', 'obs:o1', 'q:C', 'q:H']) {
    const row = desk.byKey.get(key);
    assert.equal(row.approvable, false, key);
    assert.deepEqual(approveActs(row), [], key);
  }
  assert.equal(desk.byKey.get('q:C').chip.text, 'BLOCKED');
  assert.deepEqual(approveActs(desk.byKey.get('q:A')), [], 'owner 5 Nov 2026: no card offers Monitor / Reject');
  // TEST data: the same queue is never approvable
  const t = M.buildDesk({...s, testQueue: s.monitor.queue}, {now: NOW, test: true});
  assert.deepEqual(t.lanes.find(l => l.id === 'decide').rows.filter(x => x.lane === 'approve'), [], 'T-2111: TEST rows are never Ready to take');
  for (const r of t.lanes.find(l => l.id === 'watch').rows.filter(x => x.lane === 'approve')) { assert.equal(r.approvable, false); assert.equal(r.chip.text, 'TEST'); assert.equal(r.test, true); }
  // read-only (phone / LAN): no write action at all
  const ro = M.caseSteps(desk.byKey.get('q:A'), s, {now: NOW, readOnly: true}).flatMap(st => st.actions);
  assert.deepEqual(ro, []);
});

test('T-2111: a backtest-HELD idea is Watch only with its backtest reason: no Approve, no reason box, never Take with care', () => {
  const NEG = {code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', reason: 'backtest expectancy after costs -211 rupees per lot is negative (n 406)',
    family: 'STAGED_BREAKDOWN', n: 406, t1_rate: 0.59, break_even_rate: 0.71, expectancy_after_costs: -211, stressed: -391, as_of: '2026-10-22'};
  const m = monitor();
  m.queue.held = [qItem('H', 12, {desk_action: 'WATCH', watch_reason: 'Backtest loses: −₹211/lot after costs', approval: {state: 'OVERRIDE', never: []},
    payload: {...qItem('H', 12).payload, backtest_hold: NEG}})];
  const s = src({monitor: m, limits: {...src().limits, backtest_gate: {allow_override: true}}});
  const row = M.buildDesk(s, {now: NOW}).byKey.get('q:H');
  assert.equal(row.chip.text, 'BACKTEST SAYS THIS LOSES');
  assert.equal(row.approval.mode, 'none', 'old code: an override with a written reason');
  assert.equal(row.approvable, false);
  assert.equal(row.approval.reason, 'Being tested on paper: Backtest loses: −₹211/lot after costs.');
  assert.equal(M.sectionOf(row), 'watch');
  const steps = M.caseSteps(row, s, {now: NOW});
  assert.ok(!steps.flatMap(st => st.actions).some(a => ['approve', 'override'].includes(a.id)), 'no Approve and no reason box');
  assert.ok(steps[2].lines.some(l => /HELD: watch only, not approvable/.test(l.v)));
  // a gate BLOCK the server judged WATCH is not approvable either
  const g = monitor(); g.queue.blocked = [qItem('G', 3, {desk_action: 'WATCH', watch_reason: 'Risk check fails: R:R below min',
    risk_gate: {verdict: 'BLOCK', checks: [{name: 'risk_reward', status: 'FAIL', label: 'R:R'}], reasons: ['R:R below min']}})];
  const gr = M.buildDesk(src({monitor: g}), {now: NOW}).byKey.get('q:G');
  assert.equal(gr.approval.mode, 'none'); assert.equal(M.sectionOf(gr), 'watch');
});

test('N/A steps keep their place: always seven steps in the same order', () => {
  const s = src();
  const desk = M.buildDesk(s, {now: NOW});
  for (const row of desk.rows) {
    const steps = M.caseSteps(row, s, {now: NOW});
    assert.deepEqual(steps.map(x => x.n), [1, 2, 3, 4, 5, 6, 7], row.key);
    assert.deepEqual(steps.map(x => x.id), ['alert', 'idea', 'evidence', 'risk', 'decision', 'trade', 'outcome']);
  }
  const pick = M.caseSteps(desk.byKey.get('pick:1'), s, {now: NOW});
  assert.equal(pick[2].na, true); assert.equal(pick[3].na, true); assert.equal(pick[4].na, true); assert.equal(pick[5].na, true);
  assert.match(pick[4].notes[0], /Information only: tested on paper automatically/);
  const idea = M.caseSteps(desk.byKey.get('q:A'), s, {now: NOW});
  assert.equal(idea[5].na, true); assert.equal(idea[1].na, undefined);
});

test('review 2: every level shows points and ₹ per lot; no R against a personal 1R (T-887)', () => {
  // T-887: an old caller still passing a 1R gets no R (the personal 1R is removed, T-882)
  const f = M.levelFacts({entry: 31.2, stop: 25.4, targets: [40.6], lotSize: 250, oneR: 6000});
  assert.equal(f[0].label, 'SL'); assert.ok(Math.abs(f[0].points + 5.8) < 1e-9); assert.ok(Math.abs(f[0].perLot + 1450) < 1e-6); assert.equal(f[0].r, null);
  assert.ok(Math.abs(f[1].perLot - 2350) < 1e-6);
  assert.equal(M.levelText(f[0]), 'SL 25.40 (−5.80 = −₹1,450/lot)');
  assert.equal(M.levelText(f[1]), 'T1 40.60 (+9.40 = +₹2,350/lot)');
  // T-882: no personal 1R exists, so a level without a 1R shows points and rupees only (never "R unknown")
  assert.equal(M.levelText(M.levelFacts({entry: 10, stop: 8, targets: [], lotSize: 65, oneR: null})[0]), 'SL 8.00 (−2.00 = −₹130/lot)');
  const steps = M.caseSteps(M.buildDesk(src(), {now: NOW}).byKey.get('q:A'), src(), {now: NOW});
  assert.ok(steps[1].lines.some(l => l.k === 'SL' && /−₹1,300\/lot/.test(l.v)));   // (80 - 100) x 65
});

test('review 4: idea rows show live premium vs entry with its age, "Price ran past entry" beyond the gate limit (was CHASE)', () => {
  const m = monitor();
  m.queue.items[0].liquidity = {verdict: 'OK', bid: 111, ask: 112, as_of: new Date(NOW - 4000).toISOString(), lot_size: 65, volume_lots: 480, oi_lots: 5200, limits: {max_spread_pct: 2.5, min_volume_lots: 50, min_oi_lots: 500}};
  m.queue.items[1].liquidity = {verdict: 'OK', bid: 104, ask: 105, as_of: new Date(NOW - 2000).toISOString()};
  const desk = M.buildDesk(src({monitor: m}), {now: NOW});
  const a = desk.byKey.get('q:A'), b = desk.byKey.get('q:B');
  assert.equal(a.premium.chase, true); assert.ok(a.flags.includes('Price ran 12.0% past entry'));     // 112 is 12% above 100 > limit 10 (T-1348: how far)
  assert.match(a.sub, /now 112\.00 \(\+12\.0%\)$/);   // T-1445: a fresh quote shows no age (the exact time is the tooltip)
  assert.equal(b.premium.chase, false); assert.ok(!b.flags.some(f => /^Price ran/.test(f)));
  const none = M.premiumFacts({...m.queue.items[0], risk_gate: {verdict: 'PASS', checks: []}}, NOW);
  assert.equal(none.chase, false); assert.equal(none.limit, null);              // no limit in the payload: no invented number
  const liq = M.liquidityFacts(m.queue.items[0]);
  assert.equal(liq.spread, 1); assert.equal(liq.perLot, 65); assert.equal(liq.volumeLots, 480);
});

test('discipline facts are plain text from existing data only', () => {
  const s = src();
  const desk = M.buildDesk(s, {now: NOW});
  const facts = M.disciplineFacts(desk.byKey.get('q:A'), s, NOW);
  assert.ok(facts.some(t => /4 entries so far today/.test(t)));   // 8 Oct wording: entries against the advisory limit
  assert.ok(facts.some(t => /last loss closed 7 min ago/.test(t)));
  const m = monitor(); m.active[0].tradingsymbol = 'NIFTY26O1325100PE';
  const s2 = src({monitor: m});
  const ideaFacts = M.disciplineFacts(M.buildDesk(s2, {now: NOW}).byKey.get('q:A'), s2, NOW);
  assert.ok(ideaFacts.some(t => /opposite direction, same underlying/.test(t)));
});

// ── 8 Oct 2026 (live: "F&O notifications were missing completely"; desk v2 less clear than v1). SIMULATED payloads ──
test('8 Oct: INFO alerts are counted (never silent AND invisible) with a line for the desk', () => {
  const info = (id, min, type) => ({event_id: id, event_at: iso(min), event_type: type, tier: 'info', category: 'OPTION_IDEA', symbol: 'NIFTY', tradingsymbol: 'X'});
  const d = M.buildDesk(src({monitor: monitor({alerts: [...monitor().alerts, info('i1', 3, 'IDEA_WITHDRAWN'), info('i2', 30, 'IDEA_EXPIRED'), info('i3', 40, 'IDEA_EXPIRED')]})}), {now: NOW});
  assert.equal(d.infoAlerts.events, 3);
  assert.match(M.infoAlertLine(d), /^3 info alerts today \(no sound, no banner/);
  assert.equal(M.infoAlertLine(M.buildDesk(src(), {now: NOW})), '');
});
test('8 Oct: the F&O line says alerted / failed a gate / duplicates (no count limit), with a why', () => {
  const silenced = {session: '2026-10-13', total: 3, shown: 6, by_reason: {duplicate_option: 3}, by_segment: {
    FNO: {shown: 6, silenced: 3, by_reason: {duplicate_option: 3}, budget_cap: null, budget_full_at: null}}};
  const queue = {blocked: [{segment: 'FNO'}], held: [{segment: 'FNO'}, {segment: 'STOCK'}]};
  const [line] = M.silencedLine(silenced, 'FNO', queue);
  assert.equal(line.text, 'F&O today: 4 alerted, 2 failed a gate (kept for review), 3 duplicates');
  assert.match(line.why, /no count limit/); assert.match(line.why, /notifications\.fno_count_limits in config\/ideas\.yaml/);
  assert.doesNotMatch(line.why, /your setting/i);   // T-924: no personal-setting wording
  // the old limits switched back on: the line names the rule and when the cap was first reached (IST)
  const limited = {by_segment: {FNO: {shown: 4, silenced: 140, by_reason: {session_budget: 120, window: 15, sector: 5}, budget_cap: 4, budget_full_at: '2026-10-13T10:15:00+05:30'}}};
  const [old] = M.silencedLine(limited, 'ALL', {});
  assert.match(old.text, /^F&O today: 4 alerted, 0 failed a gate \(kept for review\), 0 duplicates · 140 held back \(120 over the session count limit of 4 \(from 10:15\); 15 one per 15-min window; 5 one per sector\)$/);
  assert.match(old.why, /count limits are ON/);
  assert.equal(M.silencedLine(null), null);
  assert.equal(M.silencedLine({by_segment: {}}, 'ALL'), null);
});
test('8 Oct: v1 paper ideas: "Current stop (trailed)" with the stop at entry beside it, newest first', () => {
  assert.deepEqual(F.paperStop({stop: 105, initial_stop: 80, stop_trailed: true}), {label: 'Current stop (trailed)', value: 105, sub: 'stop at entry 80.00'});
  assert.deepEqual(F.paperStop({stop: 80, events: [{detail: {stop: 80}}]}), {label: 'Current stop', value: 80, sub: 'stop at entry 80.00'});
  const ideas = [{idea_id: 'a', entry_at: '2026-10-13T09:50:00+05:30'}, {idea_id: 'b', entry_at: '2026-10-13T11:05:00+05:30'}, {idea_id: 'c', entry_at: '2026-10-13T10:20:00+05:30'}];
  assert.deepEqual(ideas.slice().sort(F.newestEntryFirst).map(i => i.idea_id), ['b', 'c', 'a']);
});

// ── 8 Oct 2026 user decisions: carried option ideas (overnight carry allowed), "Today's summary" from 15:45, counting basis.
// SIMULATED fixtures; the exchange days are the schedule reader's committed config/session_days.json (served as the
// config/context read's schedule.session_days.days; 20 Oct 2026 is a holiday, Sun 8 Nov 2026 the Muhurat session).
const CAL = JSON.parse(fs.readFileSync(path.join(__dirname, '../config/session_days.json'), 'utf8')).days;
const istAt = (day, hm) => Date.parse(`${day}T${hm}:00+05:30`);
const carriedIdea = (opened, expiry, extra = {}) => ({idea_id: 'C1', kind: 'OPTION', status: 'ACTIVE', opened_session: opened, entry_at: `${opened}T10:05:00+05:30`,
  contract: {tradingsymbol: 'NIFTY26OCT25000CE', expiry, option_type: 'CE', underlying: 'NIFTY'}, ...extra});

test('8 Oct carry: Thursday -> Friday: gap warning, no weekend warning, 1 trading day to expiry (highlighted)', () => {
  const c = M.carryFacts(carriedIdea('2026-10-07', '2026-10-09'), CAL, istAt('2026-10-08', '15:00'));   // Thu 8 Oct
  assert.equal(c.gap, 'Carried overnight: the price can open beyond the stop (gap); the stop does not protect overnight.');
  assert.equal(c.weekend, null); assert.equal(c.nextSession, '2026-10-09');
  assert.equal(c.dte, 1); assert.equal(c.dteLow, true); assert.match(c.dteText, /^1 trading day to expiry/);
});

test('8 Oct carry: Friday -> Monday weekend warning; 5 trading days to expiry (not highlighted)', () => {
  const c = M.carryFacts(carriedIdea('2026-10-08', '2026-10-16'), CAL, istAt('2026-10-09', '15:20'));   // Fri 9 Oct
  assert.equal(c.nextSession, '2026-10-12');
  assert.match(c.weekend, /^Next session Mon 12 Oct, after the weekend \(2 non-trading days\): more time decay and a bigger gap risk\.$/);
  assert.equal(c.dte, 5); assert.equal(c.dteLow, false);
});

test('8 Oct carry: before the 20 Oct NSE holiday: holiday warning; expiry 22 Oct = 2 trading days (highlighted)', () => {
  const c = M.carryFacts(carriedIdea('2026-10-16', '2026-10-22'), CAL, istAt('2026-10-19', '14:00'));   // Mon 19 Oct
  assert.equal(c.nextSession, '2026-10-21');
  assert.match(c.weekend, /after the NSE holiday Tue 20 Oct \(1 non-trading day\)/);
  assert.equal(c.dte, 2); assert.equal(c.dteLow, true);
});

test('8 Oct carry: not carried when opened today, closed, not entered or a stock idea; unknown calendar is UNKNOWN', () => {
  const now = istAt('2026-10-08', '15:00');
  assert.equal(M.carryFacts(carriedIdea('2026-10-08', '2026-10-09'), CAL, now), null);
  assert.equal(M.carryFacts(carriedIdea('2026-10-07', '2026-10-09', {status: 'CLOSED'}), CAL, now), null);
  assert.equal(M.carryFacts(carriedIdea('2026-10-07', '2026-10-09', {status: 'PENDING'}), CAL, now), null);
  assert.equal(M.carryFacts(carriedIdea('2026-10-07', '2026-10-09', {kind: 'EQUITY'}), CAL, now), null);
  const u = M.carryFacts(carriedIdea('2026-10-07', '2026-10-09'), null, now);
  assert.match(u.weekend, /UNKNOWN/); assert.match(u.dteText, /^Trading days to expiry not known: the exchange calendar is not loaded/); assert.equal(u.dte, null);   // T-1450: in words
  const y = M.carryFacts(carriedIdea('2026-12-30', '2027-01-07'), CAL, istAt('2026-12-31', '15:00'));   // next session in 2027: not in the file
  assert.match(y.weekend, /calendar for 2027 is not loaded/);
  assert.equal(y.dte, null); assert.match(y.dteText, /^Trading days to expiry not known: the exchange calendar does not cover the days to 2027-01-07$/);
});

test('time-awareness G10 #3: a Fri 6 Nov carry names the Muhurat session Sun 8 Nov as the next session (old: Mon 9 Nov)', () => {
  const c = M.carryFacts(carriedIdea('2026-11-05', '2026-11-11'), CAL, istAt('2026-11-06', '15:00'));
  assert.equal(c.nextSession, '2026-11-08');
  assert.match(c.weekend, /^Next session Sun 8 Nov, after the weekend \(1 non-trading day\)/);
  assert.equal(c.dte, 3);   // Sun 8, Mon 9 and the expiry day Wed 11 Nov (Tue 10 Nov holiday; old: 2, the Muhurat session missing)
});

// ── T-652 (user 10 Oct ~00:40: "buy sell options are coming together"): the engine posts a bearish option idea as a PE with
// payload side SELL, meaning BUY PE (T-049: every engine option idea is a long option). The desk labels it 'BUY PE · bearish',
// its entry is "premium above", the stop is a loss and the targets a profit, exactly as a CE. Only a stock short (or an
// explicitly short-marked option) is SELL. SIMULATED fixtures.
const peItem = (id, over = {}) => qItem(id, 3, {payload: {...qItem(id, 3).payload, side: 'SELL', idea_id: `i-${id}`,
  contract: contract(`NIFTY26O13${id}PE`, 'PE', {display_name: 'NIFTY 13th w OCT 25200 PE', expiry: '2026-10-13'})}, ...over});
const stockSell = id => ({event_id: id, status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', title: 'INFY', event_at: iso(4), message: 'SIMULATED',
  payload: {symbol: 'INFY', event_type: 'NEW_IDEA', side: 'SELL', kind: 'EQUITY', price: 1500, idea_id: `i-${id}`, detail: {stop: 1520, targets: [1460]}},
  risk_gate: {verdict: 'PASS', checks: []}});
const t652Src = items => src({monitor: monitor({queue: {items, blocked: [], held: [], watch: []}})});

test('T-652 side words: option ideas are BUY CE · bullish / BUY PE · bearish; a stock SELL stays SELL; short marker only', () => {
  assert.equal(F.sideLabel({side: 'SELL', option: true, optionType: 'PE'}), 'BUY PE · bearish');
  assert.equal(F.sideLabel({side: 'BUY', option: true, optionType: 'CE'}), 'BUY CE · bullish');
  assert.equal(F.sideLabel({side: 'SELL', optionType: 'PE'}), 'BUY PE · bearish', 'an option type alone makes it an option');
  assert.equal(F.sideLabel({side: 'SELL', option: false}), 'SELL · stock idea');
  assert.equal(F.sideLabel({side: 'BUY', option: false}), 'BUY · stock');
  assert.equal(F.sideLabel({side: 'SELL', option: true, optionType: 'PE', short: true}), 'SELL PE · option selling');
  assert.equal(F.tradeSide({side: 'SELL', option: true}), 'BUY');
  assert.equal(F.tradeSide({side: 'SELL', option: false}), 'SELL');
  assert.equal(F.tradeSide({side: 'BUY', option: true, short: true}), 'SELL');
});

test('T-652 a stock SELL idea is still a short: SELL label, entry below, profit when the price falls to the target', () => {
  const s = t652Src([stockSell('S')]);
  const row = M.buildDesk(s, {now: NOW}).byKey.get('q:S');
  assert.match(row.sub, /^short · stock idea · /);   // T-2111: a Watch only card names the direction, never the order word
  const idea = M.caseSteps(row, s, {now: NOW}).find(st => st.id === 'idea');
  assert.equal(idea.chip.text, 'SELL · stock idea');
  assert.match(idea.lines.find(l => l.k === 'Entry condition').v, /^only if the price trades below 1,500\.00/);
  assert.equal(idea.headline.find(h => h.k === 'Entry').v, 'price below 1,500.00');
  assert.match(idea.lines.find(l => l.k === 'T1').v, /^T1 1,460\.00 \(\+40\.00/);   // (1500 − 1460): a profit for a short
});

test('T-652 a paper option idea (approaching) with side SELL reads as a long option; a short-marked option stays SELL', () => {
  const p = F.plainWatchRow({kind: 'approaching', name: 'NIFTY 25200 PE', src: {side: 'SELL', entry: 100, stop: 80, targets: [130], contract: {option_type: 'PE'}}});
  assert.match(p.sentence, /rises above ₹100\.00.*would BUY/);
  assert.doesNotMatch(p.sentence, /SELL/);
  const short = M.ideaSideOf({category: 'OPTION_SELL_IDEA', payload: {side: 'SELL', contract: {option_type: 'CE'}}}, null);
  assert.deepEqual([short.side, short.label], ['SELL', 'SELL CE · option selling']);
});

test('today watch excludes historical and undated unentered ideas without changing stored inputs', () => {
  const ideas = [
    {idea_id:'old-watch', symbol:'SYNTHETIC', status:'WATCH', opened_session:'2026-10-09', events:[{at:'2026-10-09T04:00:00Z'}]},
    {idea_id:'today-watch', symbol:'SYNTHETIC', status:'APPROACHING', opened_session:'2026-10-13', events:[{at:iso(5)}]},
    {idea_id:'unknown-watch', symbol:'SYNTHETIC', status:'PENDING', events:[]},
  ];
  const original = JSON.stringify(ideas);
  const desk = M.buildDesk(src({ideas}), {now:NOW});
  assert.deepEqual(desk.rows.filter(r=>r.kind==='approaching').map(r=>r.ideaId), ['today-watch']);
  assert.equal(JSON.stringify(ideas), original);
});

test('T-1348 audit: a WATCH / WATCH_ONLY / PENDING paper idea with no inbox row lists as WAITING; one with an inbox row is not repeated', () => {
  const ideas = [
    {idea_id: 'w-watch', symbol: 'SYNTHETIC', status: 'WATCH', opened_session: '2026-10-13', entry: 50, events: [{at: iso(30)}]},
    {idea_id: 'w-only', symbol: 'SYNTHETIC2', status: 'WATCH_ONLY', opened_session: '2026-10-13', events: [{at: iso(20)}]},
    {idea_id: 'w-pend', symbol: 'SYNTHETIC3', status: 'PENDING', opened_session: '2026-10-13', entry: 70, events: [{at: iso(10)}]},
    {idea_id: 'i-A', symbol: 'NIFTY', status: 'WATCH', opened_session: '2026-10-13', events: [{at: iso(5)}]},   // queue item A owns it
    {idea_id: 'w-active', symbol: 'SYNTHETIC4', status: 'ACTIVE', opened_session: '2026-10-13', events: [{at: iso(5)}]},
  ];
  const desk = M.buildDesk(src({ideas}), {now: NOW});
  const wait = desk.rows.filter(r => r.kind === 'approaching');
  assert.deepEqual(wait.map(r => r.ideaId).sort(), ['w-only', 'w-pend', 'w-watch']);
  assert.ok(wait.every(r => r.lane === 'entrywait' && !r.approvable && /^WAITING/.test(r.chip.text)), JSON.stringify(wait.map(r => [r.lane, r.chip])));
  assert.equal(desk.rows.filter(r => r.ideaId === 'i-A').length, 1);
});

test('T-1348 audit: a contract watch row shows the live premium with its age and labels the event spot with its time and age', () => {
  const w = {event_id: 'WC', category: 'OPTION_IDEA', status: 'PENDING_APPROVAL', event_at: iso(130), payload: {symbol: 'DRREDDY', event_type: 'WATCHLIST', idea_id: 'i-wc',
    contract: contract('DRREDDY26OCT1300CE', 'CE', {underlying: 'DRREDDY', display_name: 'DRREDDY OCT 1300 CE'}), detail: {level: 1290, spot: 1270}},
    quote_display: {display_only: true, state: 'LIVE', ltp: 31.5, ask: 31.8, bid: 31.2, as_of: iso(0.5), source: 'ws'}};
  const ideas = [{idea_id: 'i-wc', symbol: 'DRREDDY', status: 'WATCH', opened_session: '2026-10-13', targets: [40, 46, 52], stop: 24, underlying_invalidation: 1255, events: [{at: iso(130)}]}];
  const base = src({ideas, limits: {...src().limits, staged: {earliest: '09:45', latest_watch: '14:30', idea_expiry: '15:00'}}});
  base.monitor.queue.watch = [w];
  const desk = M.buildDesk(base, {now: NOW});
  const row = desk.byKey.get('watch:WC');
  assert.equal(row.lane, 'entrywait');
  assert.match(row.line2, /^premium 31\.80 · ask/);   // live premium and basis; T-1445: no age while the quote is fresh
  assert.match(row.line2, /DRREDDY 1,270\.00 at 09:20 \(event spot, 2 h 10 min old\)/);   // never shown as a live spot
  assert.match(row.dist, /to trigger \(from the 09:20 spot\)$/);
  const lines = M.caseSteps(row, base, {now: NOW}).find(s => s.id === 'idea').lines;
  const v = k => (lines.find(l => l.k === k) || {}).v;
  assert.match(v('Premium now'), /^31\.80/);
  assert.equal(v('Entry window'), '09:45–15:00 IST (no new watch after 14:30)');
  assert.equal(v('Targets'), 'T1 40.00 · T2 46.00 · T3 52.00');
  assert.equal(v('Stop'), '24.00');
  assert.match(v('Idea cancelled if'), /^DRREDDY crosses 1,255\.00/);
  // a stale premium says so with its age; no staged config says the window is not in this answer
  w.quote_display = {...w.quote_display, state: 'STALE', as_of: iso(6), reason: 'the quote is 360s old (limit 60s)'};
  const stale = M.buildDesk(src({ideas, monitor: {...base.monitor}}), {now: NOW}).byKey.get('watch:WC');
  assert.match(stale.line2, /^premium 31\.80 · STALE 6 min · ask/);
  assert.equal(M.caseSteps(stale, src({ideas}), {now: NOW}).find(s => s.id === 'idea').lines.find(l => l.k === 'Entry window').v, 'not in this answer');
});

// T-1327 follow-up (live 22 Oct, RELIANCE NOV 1190 PE: Desk 33.90 'delayed (Kite snapshot)' while the stream's last trade
// was 33.45). T-1720: the Desk shows the Tracker's one price-state word (live_ticks.position_price `state`; the 1 s feed's
// price_state): live / last trade / delayed / market closed. Old code: a local wording by source ('delayed (Kite snapshot)',
// the Tracker's long label), a third wording beside Trades and the quick view.
test('T-1720: a position price shows the Tracker price-state word (the Charts rail line, shared row model)', () => {
  const row = over => R.buildDesk(src({monitor: monitor({active: [pos('px', 5, over)]})}), {now: NOW}).byKey.get('pos:px');
  // T-1762: 'live' only while the answer is fresh (lib/position-price-word.js LIVE_WORD_MAX_S), so the tick carries its time
  const tick = row({price: {ltp: 110, source: 'KITE_WS_TICK', state: 'live', label: 'live · Kite stream', age_seconds: 1, delayed: false,
    price_at: new Date(NOW - 1000).toISOString()}});
  assert.match(tick.line2, /^LTP 110\.00 · live · /); assert.doesNotMatch(tick.line2, /snapshot|delayed/);
  const last = row({price: {ltp: 110, source: 'KITE_WS_TICK_LAST', state: 'last trade', label: 'last trade 11:20:05 · Kite stream (no trade since)', age_seconds: 40, delayed: true}});
  assert.match(last.line2, /^LTP 110\.00 · last trade · /);
  assert.doesNotMatch(last.line2, /snapshot|delayed|no trade since/);   // old code: the Tracker's long label
  assert.doesNotMatch(last.line2, /STALE|\d+ s\b/);                                  // T-1445: a fresh price shows no age
  // code review 23 Oct #1: when the server says stale (dead feed, sync too old), the last trade IS STALE
  const deadLast = row({quote_stale: true, quote_age_seconds: 900, price: {ltp: 110, source: 'KITE_WS_TICK_LAST', state: 'last trade', age_seconds: 900, delayed: true, stale: true}});
  assert.match(deadLast.line2, /^LTP 110\.00 · STALE · 15 min · last trade · /);
  const rest = row({price: {ltp: 110, source: 'KITE_REST_POSITIONS', state: 'delayed', label: 'delayed · Kite positions snapshot read 11:19:00', age_seconds: 20, delayed: true}});
  assert.match(rest.line2, /^LTP 110\.00 · delayed · /);                           // old code: 'delayed (Kite snapshot)'
  // the 1 s price feed overlay (price_state) wins over the older monitor block
  assert.equal(trackerPriceWord({price_state: 'last trade', price: {source: 'KITE_REST_POSITIONS', state: 'delayed'}}), 'last trade');
  assert.equal(trackerPriceWord({price: {source: 'KITE_WS_TICK'}}), '');           // no word sent: none invented from the source
  // live 23 Oct 17:07 ("9.30 live · Kite stream · Closed"): after the close the word is market closed, never "live"
  const closedRow = R.buildDesk(src({monitor: monitor({active: [pos('px', 5, {quote_state: 'MARKET_CLOSED', ltp: 9.3, price: {ltp: 9.3, source: 'KITE_WS_TICK', state: 'market closed', age_seconds: 5800}})]})}), {now: NOW}).byKey.get('pos:px');
  assert.match(closedRow.line2, /^LTP 9\.30 · market closed · /); assert.doesNotMatch(closedRow.line2, /live|market closed · market closed/);
  // T-1445: stale shows STALE · N min (whole minutes), never a clock that ticks in seconds
  const stale = row({quote_stale: true, quote_age_seconds: 400, price: {ltp: 110, source: 'KITE_REST_POSITIONS', state: 'delayed', age_seconds: 400, delayed: true}});
  assert.match(stale.line2, /^LTP 110\.00 · STALE · 6 min · delayed · /);
});

// T-1572: a held card's numbers arrive in payload.backtest_hold.figures (ideas/ideas/backtest_gate.py hold_record /
// hold_figures, the shape /monitor?view=desk sends); the line used to read them at the top level and said "backtest numbers
// not in this answer" on every live held card. SIMULATED figures.
test('T-1572 backtestHoldLine reads backtest_hold.figures (the server shape)', () => {
  const item = {payload: {backtest_hold: {gate: 'BACKTEST', status: 'HELD_BACKTEST', mode: 'enforce_negative', code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS',
    reason: 'backtest expectancy after costs -355 rupees per lot is negative (n 29279)',
    figures: {family: 'STAGED_BREAKDOWN', n: 29279, t1_rate: 0.55, break_even_t1_rate: 0.6, expectancy: -355, stressed_expectancy: -420, as_of: '2026-10-22'}}}};
  const line = M.backtestHoldLine(item);
  assert.doesNotMatch(line, /not in this answer/);
  assert.match(line, /^STAGED_BREAKDOWN · n 29279 · T1 55% vs break-even 60% · expectancy −₹355\/lot after costs \(stressed −₹420\) · as of 2026-10-22$/);
  // the old top-level keys still read (older stored events)
  assert.match(M.backtestHoldLine({payload: {backtest_hold: {family: 'X', n: 120, t1_rate: 0.5, break_even_rate: 0.4, expectancy_after_costs: 10, stressed: 5, as_of: '2026-10-01'}}}), /^X · n 120 · T1 50% vs break-even 40%/);
  // T-2887: below the small-sample floor the line says so, never a rate or rupees as fact
  assert.match(M.backtestHoldLine({payload: {backtest_hold: {family: 'X', n: 12, t1_rate: 0.5, break_even_rate: 0.4, expectancy_after_costs: 10, stressed: 5, as_of: '2026-10-01'}}}), /^X · too few trades to judge \(n=12\)/);
  // no figures anywhere: says so with the reason (T-2229: in plain words)
  assert.match(M.backtestHoldLine({payload: {backtest_hold: {family: 'Y', code: 'NO_CELL', figures: {}}}}), /^Y · backtest numbers not in this answer \(no cell\)$/);
});

// T-1478: Desk "n 29279 · −₹355/lot" vs Backtest "−₹360, 55,320 trades" for Staged breakdown PE were two facts read as
// one: the held card shows the verdict's deciding cell (this symbol or its peers, today's regime; hold_figures source /
// regime_key), the Backtest page the family over every cell. The line now names its cell. SIMULATED figures.
test('T-1478 the held card names the cell its backtest figures come from, never reads as the family total', () => {
  const figures = {family: 'STAGED_BREAKDOWN', side: 'PE', n: 29279, t1_rate: 0.55, break_even_t1_rate: 0.6, expectancy: -355, stressed_expectancy: -420,
    as_of: '2026-10-22', regime_key: 'RANGE|NORMAL_VOL|ALIGNED'};
  const peer = M.backtestHoldLine({payload: {backtest_hold: {figures: {...figures, source: 'PEER', peer_source: 'PEER:sector=METALS (n 29279)'}}}});
  assert.match(peer, /· as of 2026-10-22 · similar stocks' trades \(METALS\) in today's regime \(range, normal vol, aligned\), not the family total on the Backtest page$/);
  const own = M.backtestHoldLine({payload: {backtest_hold: {figures: {...figures, source: 'SYMBOL', symbol: 'SBICARD'}}}});
  assert.match(own, /· SBICARD's own trades in today's regime \(range, normal vol, aligned\), not the family total/);
  assert.doesNotMatch(own, /RANGE\|/);   // the regime in words, never the raw key
});
