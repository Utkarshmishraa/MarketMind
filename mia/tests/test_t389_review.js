// T-389.12 Review view, the first-run tour, the after-close review, lane cap / flood lines, and the T-400 wiring of step 4
// and the status strip (docs/designs/T-389-orchestrator-desk-redesign.md; docs/designs/T-400-risk-and-sizing.md 9.1;
// review M1/M3). SIMULATED fixtures only: never market, account or approval evidence. Pure tests (no DOM).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const dash = path.join(__dirname, '../orchestrator/dashboard');
const F = require(path.join(dash, 'desk-format.js'));
const M = require(path.join(dash, 'desk-model.js'));
const R = require(path.join(dash, 'desk-review.js'));
const T = require(path.join(dash, 'desk-tour.js'));

const NOW = Date.parse('2026-10-13T06:00:00Z');   // Tue 13 Oct 2026 11:30 IST (SIMULATED clock)
const iso = minAgo => new Date(NOW - minAgo * 60000).toISOString();
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true};
const session = {mode: 'LIVE', calendar_verified: true, closes_in_seconds: 4 * 3600, schedule};
const budget = {one_r: 6000, risk_pct: 2, equity: 300000, equity_as_of: '2026-10-13T09:02:00+05:30', live_cash: 285000, daily_limit_r: 3, max_capital_per_trade_rupees: 12000, max_capital_per_trade_pct: 4, confirmed: true};
const gate = (extra = []) => ({verdict: 'PASS', checks: [{name: 'premium_chase', status: 'PASS', limit: 10, unit: 'percent'}, {name: 'opening_window', status: 'PASS', value: '10:00', limit: '09:30'},
  {name: 'last_entry_time', status: 'PASS', value: '10:00', limit: '14:45'}, ...extra]});
const qItem = (id, minAgo, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: iso(minAgo),
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: {tradingsymbol: `NIFTY26O13${id}CE`, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', expiry: '2026-10-20'},
    detail: {stop: 80, targets: [130]}}, risk_gate: gate(), ...over});
const riskDay = {daily_budget: 18000, daily_limit_r: 3, one_r: 6000, realised_net: -1410.87, open_risk: 1724.28, used: 3135.15, remaining: 14864.85, used_pct: 17.4,
  unavailable: {}, legs: [{name: 'SIM NIFTY 25100 CE', pnl_at_stop: -1724.28, current_stop: 90}]};
const monitor = (over = {}) => ({config: {quote_stale_seconds: 120}, active: [{key: 'p1', position_id: 'p1', name: 'SIM NIFTY 25100 CE', tradingsymbol: 'NIFTY26O1325100CE', side: 'BUY',
  quantity: 65, lots: 1, lot_size: 65, avg_price: 120, ltp: 110, pnl: -650, stop: 95, current_stop: 95, opened_at: iso(60), quote_age_seconds: 2, alerts: []}],
  waiting: [], queue: {items: [qItem('A', 5), qItem('B', 20), qItem('C', 40)], blocked: [], held: [], watch: []}, alerts: [],
  alerts_policy: {enabled: true, group_window_seconds: 300, queue_visible_max: 7}, alert_stats: {flood: false},
  closed_today: {day: {realised: -1352, unrealised: -650, basis: 'FILLS_FIFO_V1'}, items: []}, ...over});
const src = (over = {}) => ({monitor: monitor(), budget, session, limits: {idea_gate: {mode: 'enforce', min_override_chars: 10}}, riskDay, ...over});

test('T-737 paper review labels firing, pending level, and watch state with their own source timestamps', () => {
  const at = '2026-10-12T08:00:00Z';
  assert.equal(R.paperIdeaTime({status: 'ACTIVE', events: [{type: 'NEW_IDEA', at}, {type: 'STOP_HIT', at: '2026-10-12T09:00:00Z'}]}, F), 'Triggered 12 Oct 13:30 IST');
  assert.equal(R.paperIdeaTime({status: 'WATCHLIST', events: [{type: 'IDEA', at}, {type: 'WATCHLIST', at: '2026-10-12T08:10:00Z'}]}, F), 'Watching 12 Oct 13:40 IST');
  assert.equal(R.paperIdeaTime({status: 'PENDING', events: [{type: 'IDEA', at}]}, F), 'Trigger set 12 Oct 13:30 IST');
  assert.equal(R.paperIdeaTime({status: 'APPROACHING', events: []}, F), 'Approaching · time unavailable');
});

test('T-400 step 4: design 9.1 lines from item.sizing, risk_day, stop_check, time_facts and exposure', () => {
  const m = monitor();
  // T-882: the server block has no lots by risk or capital and no R figures; the Kite cash binds
  m.queue.items[0].sizing = {fit: 'FITS', lots_that_fit: 43, lots_that_fit_by_cash: 43, binding: ['cash'],
    text: 'Lots that fit: 43 (by cash 43). Binding: cash.', loss_per_lot_at_stop: 1300, costs_per_lot: 62.7, slippage_per_lot: 70.2,
    loss_per_lot_all_in: 1432.9, worst_case_per_lot: 6512.4, break_even_hit_rate_after_costs: 0.4861,
    break_even_hit_rate_before_costs: 0.4, break_even_target: 't1', one_lot_notional: 6500, unavailable: {}, notes: []};
  m.queue.items[0].risk_day = riskDay;
  m.queue.items[0].stop_check = {label: 'OK', text: 'Stop 60 pts = 1.58 ATR(15m) = 0.26 daily ATR: OK.'};
  m.queue.items[0].time_facts = {plan_exit_at: '2026-10-13T15:15+05:30', minutes_to_plan_exit: 225, mis_square_off_at: '15:26', fo_close_at: '15:40', dte_calendar: 7, dte_trading: 5,
    expires_today: false, theta_to_plan_exit_rupees_per_lot: 46, theta_to_plan_exit_r: 0.01, theta_per_day_points: -14.61, unavailable: {}};
  m.queue.items[0].exposure = {status: 'RELATED', window_sessions: 60, combined_open_risk_r: 0.53, related: [{name: 'SIM BANKNIFTY 56500 PE', same_underlying: false, same_direction: false, rho: 0.81}]};
  const s = src({monitor: m});
  const row = M.buildDesk(s, {now: NOW}).byKey.get('q:A');
  const step = M.caseSteps(row, s, {now: NOW})[3];
  const v = k => (step.lines.find(l => l.k === k) || {}).v;
  // T-882: no 1R, daily budget or capital-cap lines (no personal rules), even when the budget body still carries them
  assert.equal(v('1R'), undefined); assert.equal(v('Daily budget'), undefined);
  assert.deepEqual(step.lines.map(l => l.k).slice(0, 6), ['Sizing facts', 'Open risk', '1 lot', 'Kite cash', 'Lots that fit', 'Worst case']);   // T-1120: the one facts line first
  assert.equal(v('Open risk'), 'Open risk at the stops ₹1,724.28 (your tracked trades)');
  assert.doesNotMatch(v('Open risk'), /budget|left|\bR\b|−₹1,411/);   // T-612.7 (Q3): no realised P&L figure
  assert.equal(v('Kite cash'), '₹2,85,000');
  // T-882: rupees only, no R multiple
  assert.equal(v('1 lot'), 'risk to stop ₹1,300 + charges ₹62.7 + slippage ₹70.2 = ₹1,432.9');
  assert.equal(v('Lots that fit'), 'Lots that fit: 43 (by cash 43). Binding: cash.');
  assert.equal(v('Worst case'), '₹6,512.4 per lot if the premium goes to zero');
  assert.equal(v('Capital'), '1 lot ₹6,500');
  assert.equal(v('Break-even'), '48.6 % after costs (40.0 % before) at t1');
  assert.match(v('Stop vs vol'), /1\.58 ATR\(15m\).*OK/);
  assert.match(v('Time'), /plan exit 15:15 \(225 min\) · Zerodha MIS square-off 15:26 \(MIS only\) · F&O close 15:40 · DTE 7 \(calendar\)/);
  assert.match(v('Theta'), /₹46\/lot to plan exit \(MODELLED\) · −14\.61 pts\/day/);   // T-887: no R against a 1R
  assert.match(v('Related'), /you hold SIM BANKNIFTY 56500 PE \(opposite direction\) · ρ 0\.81 \(60 sessions\) · together 0\.53 R/);
  // UNAVAILABLE stays a word with its reason, never a number
  const m2 = monitor();
  // T-882: the only lots constraint left is the Kite cash; unknown cash is UNAVAILABLE with its reason, no "at most"
  m2.queue.items[0].sizing = {fit: 'UNAVAILABLE', lots_that_fit: null, at_most: null, unavailable: {cash: 'Kite margins unavailable: SESSION_INVALID'}, text: null,
    loss_per_lot_at_stop: 1300, loss_per_lot_all_in: null, unavailable_costs: null};
  m2.queue.items[0].time_facts = {unavailable: {plan_exit: 'early_exit.yaml time_stop.last_exit_ist not readable', theta: 'IV, spot, strike or lot unavailable: Greeks not computed', expiry: 'contract expiry unknown'}};
  m2.queue.items[0].exposure = {status: 'UNKNOWN', reason: 'Trade Tracker unreachable'};
  const s2 = src({monitor: m2, riskDay: {daily_budget: 18000, daily_limit_r: 3, unavailable: {used: 'no stop set on SIM X'}}});
  const st2 = M.caseSteps(M.buildDesk(s2, {now: NOW}).byKey.get('q:A'), s2, {now: NOW})[3];
  const v2 = k => (st2.lines.find(l => l.k === k) || {}).v;
  // T-882: the day line is "Open risk", with the reason as a word, never a number
  assert.equal(v2('Daily budget'), undefined);
  assert.equal(v2('Open risk'), 'Open risk UNAVAILABLE: no stop set on SIM X');
  assert.equal(v2('Lots that fit'), 'Lots that fit: UNAVAILABLE (cash: Kite margins unavailable: SESSION_INVALID)');
  assert.match(v2('Time'), /plan exit UNAVAILABLE \(early_exit\.yaml/);
  assert.match(v2('Theta'), /^UNAVAILABLE: IV, spot/);
  assert.match(v2('Related'), /^UNAVAILABLE: Trade Tracker unreachable/);
  assert.match(v2('Break-even'), /^UNAVAILABLE/);
});

test('T-400 strip and open trade: realised net · open risk · daily budget used from /risk-day; risk from the entry (review M1)', () => {
  const f = M.riskDayFacts(riskDay);
  // T-882: no daily budget used and no R on the strip; open risk at the stops in rupees
  assert.equal(f.strip, 'Open risk ₹1,724.28');
  assert.doesNotMatch(f.strip, /budget|\bR\b|%/);
  assert.doesNotMatch(f.strip + f.text, /−₹1,411/, 'T-612.7 (Q3): no P&L figure on the desk strip');
  assert.equal(f.ok, true);
  const missing = M.riskDayFacts({daily_budget: 18000, unavailable: {used: 'no stop set on SIM NIFTY 25000 PE'}});
  // T-882: "Open risk UNAVAILABLE" with the position named, no number
  assert.equal(missing.strip, 'Open risk UNAVAILABLE: no stop set on SIM NIFTY 25000 PE');
  assert.equal(M.riskDayFacts(null).ok, false);
  assert.equal(M.stripFacts(src(), NOW).riskDay.strip, f.strip);
  // open trade: from the average entry 120 to the stop 95 (not from the LTP 110), with charges when /risk-day has the leg
  const s = src();
  const pos = M.caseSteps(M.buildDesk(s, {now: NOW}).byKey.get('pos:p1'), s, {now: NOW})[3];
  assert.match(pos.lines[0].v, /^−₹1,724 if the stop 95\.00 fills \(from entry 120\.00, charges and slippage included\)$/);   // T-887: no R vs 1R
  const s2 = src({riskDay: null});
  const pos2 = M.caseSteps(M.buildDesk(s2, {now: NOW}).byKey.get('pos:p1'), s2, {now: NOW})[3];
  assert.match(pos2.lines[0].v, /^−₹1,625 if the stop 95\.00 fills \(from entry 120\.00, gross: charges not included/);   // (95 - 120) x 65
  const ui = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(ui, /risk-day/); assert.doesNotMatch(ui, /LTP to its current stop/);
});

test('cap line: today\'s new ideas past the daily cap fold at the bottom of To approve; no cap, TEST or own trades never fold', () => {
  const s = src();
  const lane = d => { const l = d.lanes.find(x => x.id === 'decide'); return {...l, rows: l.rows.filter(r => r.lane === 'approve')}; };   // T-1401: Decide now
  const none = M.buildDesk(s, {now: NOW});
  assert.equal(lane(none).capped, 0); assert.deepEqual(lane(none).rows.map(r => r.key), ['q:C', 'q:B', 'q:A']);   // owner 23 Oct: oldest first in a band
  const capped = M.buildDesk(s, {now: NOW, alertCap: 2});
  assert.equal(lane(capped).capped, 1);                                   // the earliest two of today stay; the newest folds
  assert.deepEqual(lane(capped).rows.map(r => r.key), ['q:C', 'q:B']);
  assert.deepEqual(lane(capped).cappedEvents, ['A']);
  const open = M.buildDesk(s, {now: NOW, alertCap: 2, capOpen: true});
  assert.deepEqual(lane(open).rows.map(r => [r.key, Boolean(r.capped)]), [['q:C', false], ['q:B', false], ['q:A', true]]);
  assert.equal(lane(M.buildDesk(s, {now: NOW, alertCap: null})).capped, 0);
  assert.equal(lane(M.buildDesk({...s, testQueue: s.monitor.queue}, {now: NOW, test: true, alertCap: 1})).capped, 0);
  assert.equal(M.buildDesk(s, {now: NOW, alertCap: 1}).lanes.find(l => l.id === 'active').rows.length, 1);   // own trades untouched
});

test('flood mode: ACTION alerts grouped by type all day; CRITICAL never grouped; alerts on no row are listed', () => {
  const alerts = [0, 20, 40].map(i => ({event_id: `n${i}`, event_at: iso(i), event_type: 'STOP_NEAR', tier: 'action', position_id: 'p1', tradingsymbol: 'NIFTY26O1325100CE'}))
    .concat([{event_id: 'c1', event_at: iso(1), event_type: 'STOP_HIT', tier: 'critical', position_id: 'p1'}, {event_id: 'c2', event_at: iso(2), event_type: 'STOP_HIT', tier: 'critical', position_id: 'p1'},
      {event_id: 'd1', event_at: iso(3), event_type: 'WATCH_LOST', tier: 'action'}]);   // T-890: a live no-row type (DAILY_BUDGET_LOW is retired)
  const calm = M.buildDesk(src({monitor: monitor({alerts})}), {now: NOW});
  assert.equal(calm.flood, null);
  assert.equal(calm.byKey.get('pos:p1').alerts.filter(g => g.tier === 'action').length, 3);   // 20 min apart > 300 s window
  const fl = M.buildDesk(src({monitor: monitor({alerts, alert_stats: {flood: true, flood_threshold: 10, window_minutes: 10, current_window: 14}})}), {now: NOW});
  const row = fl.byKey.get('pos:p1');
  assert.equal(row.alerts.filter(g => g.tier === 'action').length, 1); assert.equal(row.alerts.find(g => g.tier === 'action').count, 3);
  assert.equal(row.alerts.filter(g => g.tier === 'critical').length, 2);
  assert.deepEqual(fl.flood.groups.map(g => [g.type, g.events, g.rows]), [['STOP_NEAR', 3, 1], ['WATCH_LOST', 1, 0]]);
  assert.deepEqual(fl.looseOpen.map(g => g.id), ['d1']);
});

test('after the close: rules kept / broken from fills and rules; missing inputs are UNAVAILABLE, never guessed', () => {
  const closed = {key: 'p1', name: 'SIM NIFTY 25100 CE', tradingsymbol: 'NIFTY26O1325100CE', side: 'BUY', quantity: 65, avg_price: 92.6, exit_price: 71.8, opened_at: iso(120), closed_at: iso(100), pnl: -1352};
  const seen = new Map([['p1', {key: 'p1', side: 'BUY', quantity: 65, stop: 76.6, current_stop: 76.6, opened_at: iso(120), link: {idea_id: 'i-1'}, idea: {idea_id: 'i-1', entry: 82.8},
    early_exit: {history: [{evidence: {last_exit_ist: '15:15'}}]}}]]);
  const ideas = [{idea_id: 'i-1', events: [{type: 'NEW_IDEA', at: iso(123)}]}];
  const s = src({monitor: monitor({active: [], closed_today: {items: [closed]}, alerts: [{event_id: 'x', event_type: 'STOP_HIT', tier: 'critical', tradingsymbol: 'NIFTY26O1325100CE', event_at: iso(103)}]}), seen, ideas,
    outcomes: {items: [{idea_id: 'i-1', mae_r: -1.4, mfe_r: 0.3}]}});
  const desk = M.buildDesk(s, {now: NOW});
  assert.equal(desk.rows.some(r => r.kind === 'closed'), false, 'T-612 (Q4): no closed trade on the desk');
  assert.ok(desk.critical.some(c => c.closed && c.group.latest.event_id === 'x'), 'T-612.3: the stop alert of the closed leg still counts as CRITICAL until acknowledged');
  const row = desk.closedRows.find(r => r.kind === 'closed');   // kept for Review › Your closed trades
  assert.equal(row.chip.text, 'RULES BROKEN');
  const rv = M.closedReview(row, s, {now: NOW});
  assert.deepEqual(rv.broken, ['chase limit', 'stop']);
  assert.deepEqual(rv.kept.sort(), ['entry window', 'plan exit', 'stop at entry']);
  const v = k => (rv.lines.find(l => l.k.startsWith(k)) || {}).v;
  assert.match(v('Result'), /−₹1,352 gross \(your fills\) · −20\.80 pts · trade R −1\.30 gross · net UNAVAILABLE/);
  assert.match(v('Exit'), /after stop hit/);
  assert.match(v('Entry vs chase limit 10%'), /\+11\.8% vs idea entry 82\.80 · broken/);
  assert.match(v('Exit at the stop'), /4\.80 pts past the stop 76\.60 = ₹312 = 0\.30 trade R/);
  assert.match(v('Alert vs your entry'), /\(\+3 min\)/);
  assert.match(v('MAE / MFE'), /^UNAVAILABLE: .* linked idea \(paper\): worst −?-?1\.40 R, best 0\.30 R/);
  assert.equal(rv.toLearn, '2 rules broken: chase limit and stop. The slip past the stop cost 0.30 trade R.');
  assert.equal(M.caseSteps(row, s, {now: NOW})[6].title, 'Outcome and what to learn');
  // a trade this page never saw open: stop-based checks are UNAVAILABLE, nothing is broken by assumption
  const s2 = {...s, seen: new Map()};
  const rv2 = M.closedReview(row, s2, {now: NOW});
  assert.deepEqual(rv2.broken, []);
  assert.ok(rv2.unchecked.includes('stop at entry') && rv2.unchecked.includes('stop') && rv2.unchecked.includes('plan exit'));
  assert.match(rv2.toLearn, /^Nothing broken among the 1 rule that could be checked; 3 could not be checked \(UNAVAILABLE\)\.$/);
  assert.equal(rv2.badge.text, 'PARTLY CHECKED');
  for (const l of [...rv.lines, ...rv2.lines]) assert.doesNotMatch(l.v, /you should|buy now|book now|STRONG|certain/i);
});

test('Review view: every old-layout part has a place; sections exist; registered in index.html and both allow-lists', () => {
  const ids = new Set(R.SECTIONS.map(s => s.id));
  for (const want of ['outcomes', 'closed', 'alerts', 'replay', 'test', 'diagnostics', 'operations']) assert.ok(ids.has(want), want);
  for (const [old, where] of R.MAP) assert.ok(where === 'desk' || where === 'shell' || ids.has(where), `${old} -> ${where}`);   // T-1401: 'shell' = the web app's header / Market panel / Alert box
  for (const id of ['outcomes', 'alerts', 'replay', 'test', 'paper', 'scanner', 'markets', 'diagnostics', 'operations']) assert.ok(R.MAP.some(([, w]) => w === id), `nothing maps to ${id}`);
  assert.ok(R.MAP.some(([old]) => /CSV/.test(old)), 'CSV export kept');
  const html = fs.readFileSync(path.join(dash, 'index.html'), 'utf8');
  assert.ok(html.indexOf('/desk-v2.js') < html.indexOf('/desk-review.js') && html.indexOf('/desk-review.js') < html.indexOf('/desk-tour.js'));
  const api = fs.readFileSync(path.join(dash, '../api.py'), 'utf8').split('async def operational_script', 2)[1].split('raise HTTPException', 1)[0];
  assert.ok(api.includes("'desk-review'") && api.includes("'desk-tour'"));
  const routes = fs.readFileSync(path.join(dash, '../../web/lib/orchestrator-routes.cjs'), 'utf8');
  assert.ok(routes.includes("'desk-review.js'") && routes.includes("'desk-tour.js'"));
  const rv = fs.readFileSync(path.join(dash, 'desk-review.js'), 'utf8');
  assert.doesNotMatch(rv, /innerHTML|place_order|modify_order|cancel_order/);
  assert.match(rv, /alerts\/history\.csv/);
});

test('T-833 Session outcomes links to the paper ledger page', () => {
  assert.equal(typeof R.paperLedgerHref, 'function');
  assert.equal(R.paperLedgerHref('http://localhost:3000/orchestrator'), 'http://localhost:3000/paper-ledger');
  assert.equal(R.paperLedgerHref('https://marketmind.example/orchestrator'), 'https://marketmind.example/paper-ledger');
  assert.equal(R.paperLedgerHref('', new URL('http://127.0.0.1:8001/')), 'http://127.0.0.1:3000/paper-ledger');
  assert.equal(R.paperLedgerHref('', new URL('https://desk.marketmind.example/')), '/paper-ledger');
});

test('tour: 4-6 non-modal steps; offered once per version, never by itself during the session; storage guarded', () => {
  assert.ok(T.STEPS.length >= 4 && T.STEPS.length <= 6);
  assert.equal(T.decide({seenVersion: null, phaseId: 'closed'}), 'start');
  assert.equal(T.decide({seenVersion: null, phaseId: 'pre'}), 'start');
  for (const p of ['opening', 'live', 'last', 'unknown', undefined]) assert.equal(T.decide({seenVersion: null, phaseId: p}), 'chip', String(p));
  assert.equal(T.decide({seenVersion: T.VERSION, phaseId: 'closed'}), 'none');
  const js = fs.readFileSync(path.join(dash, 'desk-tour.js'), 'utf8');
  assert.match(js, /aria-modal', 'false'/);
  assert.doesNotMatch(js, /dv-overlay|inert|preventDefault\(\)/);       // no overlay, no focus trap, no swallowed click
  assert.equal((js.match(/root.localStorage/g) || []).length, (js.match(/try \{ (?:return )?root\.localStorage/g) || []).length, 'every storage access is inside try');
  const ui = fs.readFileSync(path.join(dash, 'desk-v2.js'), 'utf8');
  assert.match(ui, /MIA_DESK_TOUR\?\.start/);                            // replayable from the ? menu
});
