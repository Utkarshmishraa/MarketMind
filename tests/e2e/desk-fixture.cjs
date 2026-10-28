// Shared SIMULATED Desk HTTP fixture (T-886 step 1). No external service access.
const http = require('node:http');
// 8 Oct 2026: the page clock is FROZEN (Playwright clock.setFixedTime) so the result never depends on the time of day the
// run happens (the strip once wrapped only after 15:15 IST). T0 = today 11:30 IST, in session; the post-close and the
// closing-auction cases below freeze the clock at their own times. Fixture times are relative to T0.
const IST_DAY = new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'});
const istAt = hm => Date.parse(`${IST_DAY}T${hm}:00+05:30`);
const T0 = istAt('11:30');   // fixture times are fixed for the run, so immutable keys stay immutable
const iso = minAgo => new Date(T0 - minAgo * 60000).toISOString();

function createServer() {
const posts = [], requests = [];
// T-1657: GET/POST /api/orchestrator/ideas/{idea_id}/process (journal.process_vocabulary + add_process_entry), SIMULATED
const PROCESS_VOCAB = {failure_codes: ['NO_FOLLOW_THROUGH', 'LATE_ENTRY_CHASE', 'IV_CRUSH'], limits: {rule_broken: 128, note: 500, mood: 32}, rule_needed_when_not_followed: true};
const processNotes = new Map();
let entries = false;   // T-1607: /history/latest lists its SIMULATED entry alerts only when a spec asks (/__fixture/entries?on=1)
let slowMonitor = false, riskDayMode = 'ok';
// T-602: /monitor?view=desk leaves each entry card's evidence out (server ideas/router.py DESK_DETAIL_KEYS); the case file
// reads it from GET /inbox/{event_id}. detailMode 'ok' | 'slow' (1.5 s) | 'fail' (503); detailCalls records each read.
const DESK_DETAIL_KEYS = ['sizing', 'risk_day', 'time_facts', 'stop_check', 'exposure', 'guardrails', 'message', 'history', 'backtest'];
let detailMode = 'ok';
let approachDup = false;   // T-863: /__fixture/approachdup?on=1 adds the pending APPROACHING notice of idea i-approach
let dupIdea = false;   // T-856: /__fixture/dupidea?on=1 adds a newer ACTIVATED event for the idea of q:25100 (i-25100)
// T-586: /api/orchestrator/events (SIMULATED SSE). /__fixture/sse?mode=on serves the stream (mode=down: 503 and every open
// stream ends; default off: 404 as before, so the other cases see no events). /__fixture/newidea?on=1 adds the pending
// idea q:25350 to /monitor; &push=1 also sends a 'change' new_idea frame, then monitor_changed (T-1380), to every open stream. The reply counts connects.
let sseMode = 'off', sseSeq = 0, sseConnects = 0, newIdea = false;
const sseClients = new Set();
let backtestState = 'CURRENT';   // T-978: /__fixture/backtest?state=STALE|UNAVAILABLE|CURRENT sets day-policy backtest_results
// T-1448: /__fixture/sessionplan?state=PENDING|LAPSED|UNAVAILABLE sets the premarket-plan session_plan (SIMULATED)
let sessionPlanState = 'PENDING';
function sessionPlan() {
  const day = new Date(T0).toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'});
  const levels = {bullish_above: 25210.5, bearish_below: 25080, upside: [25260, 25300], downside: [25030, 24990], previous_close: 25150, atr: 190};
  const row = (session, status) => ({event_id: `INDEX_PLAN:NIFTY:${session}`, session, set_at: `${session}T09:30:00+05:30`, set_at_ist: '09:30',
    status, inbox_status: status === 'LAPSED' ? 'LAPSED' : 'PENDING_APPROVAL', window_closes_at: `${session}T15:40:00+05:30`, window_closes_ist: '15:40',
    lapsed_at: status === 'LAPSED' ? `${session}T15:40:00+05:30` : null, lapsed_at_ist: status === 'LAPSED' ? '15:40' : null, levels,
    contracts: {CE: {label: 'SIMULATED NIFTY 25200 CE', lot_size: 65}}, contract_reasons: {PE: 'no PE contract (SIMULATED)'},
    text: 'Bias: bullish above 25,210.5; bearish below 25,080.'});
  const history = [{...row('2026-10-01', 'LAPSED'), levels: {...levels, bullish_above: 25120, bearish_below: 24990}}];
  const stale = sessionPlanState === 'LAPSED';
  const bias = {value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: stale ? `${day}T13:50:00+05:30` : iso(5), stale, reason: null};
  if (sessionPlanState === 'UNAVAILABLE') return {bias, today: null, history, status: 'UNAVAILABLE', reason: 'no NIFTY plan recorded today yet (SIMULATED)'};
  return {bias, today: row(day, sessionPlanState), history, status: sessionPlanState, reason: null};
}
// T-1392: Test a day (SIMULATED). /__fixture/testday?freeze=1 holds the change freeze; a POST queues a run; the run of
// 2026-10-22 is finished (window 09:15-09:45 IST); its desk?at= queue has TD1 from 09:20 and TD2 from 09:30.
let testDayFreeze = false;
const TEST_DAY_DONE = {run_id: '2026-10-22_20261022T130000Z', session: '2026-10-22', state: 'DONE', requested_at: '2026-10-22T18:30:00+05:30',
  window: {start: '2026-10-22T09:15:00+05:30', end: '2026-10-22T09:45:00+05:30'}, summary: {alerts: 2, watch_only: 1, status: 'DATA_GAP', diff: {SAME: 1, TIMING: 1}}};
let testDayRuns = [TEST_DAY_DONE];
let quoteFeed = null;   // T-826: /__fixture/quotefeed?state=UNAVAILABLE puts the shared quote-feed state on /monitor
const detailCalls = [];
const deskView = body => {
  // T-1586 (router.desk_row): a list row's idea_status is its word and reason only; the facts are on the detail read
  const listStatus = s => s && typeof s === 'object' ? {status: s.status, word: s.word, reason: s.reason} : s;
  const strip = i => Object.fromEntries(Object.entries(i).filter(([k]) => !DESK_DETAIL_KEYS.includes(k)).map(([k, v]) => [k, k === 'idea_status' ? listStatus(v) : v]));
  const q = {...body.queue};
  for (const lane of ['items', 'blocked', 'held']) q[lane] = (q[lane] || []).map(strip);
  return {...body, queue: q, view: 'desk'};
};
let tick = 0, acks = new Map(), extra = false, capValue = null, flood = false, sessionMode = 'LIVE';
// T-603 (desk tabs): /__fixture/t603?on=1 adds cash-equity rows (two stock ideas BUY / SELL, an NSE position, a stock watch
// card) and a short option position; ?more=1 adds a third stock idea (the hidden-tab badge pulse). SIMULATED.
let t603 = false, t603More = false;
// T-612: /__fixture/t612?on=1 adds an idea-linked open position (pLINK), a CRITICAL stop alert on the closed 24900 PE leg and a
// paper idea (not approved, lapsed, then T1 on paper) in GET /ideas. SIMULATED.
let t612 = false;
// T-652: /__fixture/t652?on=1 adds a bearish option idea as the engine posts it: a PE contract with payload side SELL (= BUY PE,
// T-049: every engine option idea is a long option). SIMULATED.
let t652 = false;
// T-1220: /__fixture/t1220?on=1 adds the "Options to watch" block (desk_watch.tracking_list shape, SIMULATED): one row per
// state group; &window=closed answers the watchlist as outside its window (the panel then lists the tracked rows only)
let t1220 = false, t1220Closed = false;
const trackingBlock = () => ({title: 'Options to watch', available: true, information_only: true, source: 'staged ideas engine (idea store); read-only', as_of: iso(0),
  counts: {waiting: 2, triggered: 1, ended: 1}, empty: null, rows: [
    {key: 'tr:a1', idea_id: 'a1', symbol: 'NIFTY', contract: 'SIMULATED NIFTY 28 OCT 25200 CE', side: 'CE', state: 'APPROACHING', group: 'waiting', level: 25200, waits_for: 'NIFTY above 25,200 (previous-day high)', event: 'APPROACHING', since: '11:20', at: iso(10), age_seconds: 600, source: 'staged engine · APPROACHING · kite', watch_only: false},
    {key: 'tr:w1', idea_id: 'w1', symbol: 'SIMVBL', contract: 'SIMULATED SIMVBL 28 OCT 420 PE', side: 'PE', state: 'WATCHING', group: 'waiting', level: 431.25, waits_for: 'SIMVBL below ₹431.25 (previous-day low)', event: 'WATCHLIST', since: '09:58', at: iso(92), age_seconds: 5520, source: 'staged engine · WATCHLIST · kite', watch_only: false},
    {key: 'tr:t1', idea_id: 't1', symbol: 'SIMHUL', contract: 'SIMULATED SIMHUL 28 OCT 1860 PE', side: 'PE', state: 'TRIGGERED', group: 'triggered', level: 31.5, waits_for: 'entry ₹31.50 traded · open', event: 'ACTIVATED', since: '10:24', at: iso(66), age_seconds: 3960, source: 'staged engine · ACTIVATED · kite', watch_only: false},
    {key: 'tr:x1', idea_id: 'x1', symbol: 'SIMBJF', contract: 'SIMULATED SIMBJF 28 OCT 1720 PE', side: 'PE', state: 'ENTRY NOT TRIGGERED', group: 'ended', level: 20, waits_for: 'entry ₹20.00 did not trade before the cut-off', event: 'IDEA_EXPIRED', since: '11:00', at: iso(30), age_seconds: 1800, source: 'staged engine · IDEA_EXPIRED · kite', watch_only: false}]});
// T-589: /__fixture/t589?on=1 makes the after-close inputs old, as they are at 16:30: the NIFTY context 47 min old and flagged
// stale by the server, every position quote stale (2,800 s). /__fixture/session?closes=<s>&label=<text> sets the session
// countdown and the server label (the last 30 min, the closing auction). SIMULATED.
let t589 = false, sessionCloses = null, sessionLabel = null;
// T-870 / T-872: q:25100 is a staged breakout idea (its shadow backtest-gate verdict names the family, as backtest_gate.py
// evaluate does); GET /api/orchestrator/family-evidence answers in the family_evidence.py shape with SIMULATED study
// numbers. /__fixture/familyevidence?mode=fail makes it 503 (the Desk then says "Measured: unavailable").
let familyEvidenceMode = 'ok';
const stagedIdea = item => ({...item, payload: {...item.payload, backtest_gate: {verdict: 'N/A', code: 'SIMULATED', mode: 'shadow', family: 'STAGED_BREAKOUT'}}});
const feEdge = (group, label, measure, ns, ci, n, sessions, dev) => ({group, group_label: label, measure_name: 'underlying T1 before stop (live rules, B0)', no_skill_basis: 'timed driftless walk with the same distances (SIMULATED)',
  verdict: ci[1] + 0.005 < ns ? 'BELOW_CHANCE' : ci[0] - 0.005 > ns ? 'ABOVE_CHANCE' : 'AT_CHANCE', verdict_reason: 'SIMULATED (symmetric 95 % interval rule)', measure, no_skill_rate: ns, ci, ci_rounding: 0.005, n, sessions, split: 'held_out', layer: 'MODELLED', as_of: '2026-10-16',
  source: 'SIMULATED fixture study', study: 'SIMULATED', variant: 'B0', development: dev, history: []});
const familyEvidence = () => ({never_a_gate: true, min_n: 30, basis_file: 'mia/config/family_basis.yaml', note: 'SIMULATED fixture',
  verdict_rule: 'SIMULATED: below only when the 95 % interval is under the no-skill rate, above only when it is over it; else no edge shown.',
  families: {STAGED_BREAKOUT: {family: 'STAGED_BREAKOUT', label: 'Staged option breakout (CE)', basis: 'rules fitted to 15 alerts of an external app', source: 'mia/config/ideas.yaml staged (SIMULATED)',
    status: 'MEASURED_BELOW_CHANCE', primary_group: 'stock',
    edge: feEdge('STOCK_CE', 'stock CE entries', 0.559, 0.603, [0.53, 0.59], null, 8, {verdict: 'BELOW_CHANCE', measure: 0.538, no_skill_rate: 0.593, ci: [0.50, 0.57], n: null, sessions: 25, split: 'development', layer: 'MODELLED', as_of: '2026-10-16'}),
    groups: {stock: feEdge('STOCK_CE', 'stock CE entries', 0.559, 0.603, [0.53, 0.59], null, 8, null), NIFTY: feEdge('NIFTY', 'NIFTY staged entries (CE and PE together)', 0.464, 0.519, [0.43, 0.50], 690, 121, null)}}}});
const paperIdea = () => ({idea_id: 'i-paper', status: 'CLOSED', symbol: 'NIFTY', kind: 'OPTION', segment: 'FNO', entry: 100, stop: 80, targets: [130], contract: contract('NIFTY26OCTPAPERCE', 'CE', {display_name: 'NIFTY OCT 25050 CE'}),
  events: [{type: 'NEW_IDEA', at: iso(45)}, {type: 'TARGET_1_HIT', at: iso(5)}], approval: {inbox_status: 'LAPSED', approved: false, link_state: null}});
const stockIdea = (id, minAgo, side) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', title: `SIMULATED ${id}`, event_at: iso(minAgo), message: `SIMULATED stock idea ${id}`,
  payload: {symbol: `SIM${id}`, event_type: 'NEW_IDEA', side, kind: 'EQUITY', price: 1500, entry: 1500, idea_id: `i-${id}`, detail: {stop: side === 'BUY' ? 1480 : 1520, targets: [side === 'BUY' ? 1540 : 1460], reasons: ['SIMULATED reason'], horizon: side === 'BUY' ? 'FLASH' : 'INTRADAY'}},
  risk_gate: {verdict: 'PASS', checks: []}, sizing, risk_day: riskDay, ...take(minAgo)});
// T-409 / U1: the NIFTY market-context card (shape of GET /api/orchestrator/nifty-context, nifty_context.assemble), SIMULATED
let niftyCtx = 'ok';
let marketCtx = 'off', marketCtxCalls = 0;   // T-1559 (route below)
const heldCtx = [];
const niftyContext = () => ({kind: 'NIFTY_MARKET_CONTEXT', as_of: iso(0.3), information_only: true, entry_alerts: false,
  source: {state: 'SINGLE_SOURCE', keys: ['ZERODHA'], label: 'Single live source: Kite'},
  summary: {bias: 'BULLISH', strength: 2, text: 'Trend up, next resistance 25,250.00', close: 25184.3, regime: 'TREND_UP', regime_confidence: 'MODERATE', regime_15m: 'TREND_UP', trend_60m: 'ABOVE_EMA20', forecast_state: 'WATCH_CE', breadth: 'POSITIVE'},
  levels: {previous_day: {date: '2026-10-07', high: 25230.5, low: 25010.25, close: 25120, basis: 'Kite 5-minute index bars (SIMULATED)'}, opening_range: {high: 25160, low: 25090, minutes: 15, complete: true}, day_open: 25110, nearest_support: 25100, nearest_resistance: 25250, atr_5m: 18.4},
  integrity: {status: 'PASS', phase: 'CONTINUOUS', failed: [], unavailable: [], source_line: 'Single live source: Kite (Insight is computed from Kite and is not an independent source)',
    checks: [{name: 'SPOT_FRESH', status: 'PASS', mode: 'blocking', detail: 'Kite NIFTY observation is 3 s old (limit 60 s)'}, {name: 'PARITY_FORWARD', status: 'REPORT_ONLY', mode: 'report', detail: 'band UNCALIBRATED: recorded, never blocks yet'}]},
  notes: [], age_seconds: 18, stale: false,
  insight: {available: true, source_label: 'Insight (computed from Kite data: not an independent source)', as_of: iso(0.5), stale: false, oi_support: {strike: 25000}, oi_resistance: {strike: 25300}, pcr: {value: 1.12, band: 'NEUTRAL'}, max_pain: {strike: 25100}},
  staged_nifty_ideas: [{idea_id: 'i-n1', status: 'ACTIVE', family: 'STAGED_BREAKOUT', side: 'BULLISH', contract: 'SIMULATED NIFTY OCT 25200 CE', carried: false, context: {agreement: 'AGREES', why: 'context bullish, idea bullish'}}],
  label_note: 'Context label only: it never approves, ranks, gates or sounds an idea (U1).', pre_break_notice: null});
let watchTick = 0;
const deskWatch = n => ({as_of: iso(0), information_only: true, entry_alerts: false,
  bias: {state: 'OK', side: 'CALLS', text: 'NIFTY bias: calls side since 10:05', since_ist: '10:05', why: 'Context, not a signal: the staged ideas are the alert source',
    constants: {confirm_bars: 3, band_atr: 1, bar_minutes: 5, status: 'UNCALIBRATED'}},
  rule_contract: {available: true, label: 'Rule-based (UNPROVEN), not advice: the staged ideas engine still decides alerts; check the setup before acting',
    text: "Rule's contract: SIMULATED NIFTY 13 OCT 25100 CE (weekly)", lot_size: 75, premium: {ltp: 118, age_seconds: 2 + (n % 4)},
    truth: {verified: true, checks: [{name: 'CONTRACT_LISTED', status: 'PASS', detail: 'SIMULATED'}, {name: 'QUOTE_FRESH', status: 'PASS', detail: 'SIMULATED'}]},
    risk: {available: true, lot_size: 75, risk_per_lot: 2100, stop: 90, r: 0.35},
    insight: {label: 'Kite-derived (not independent)', items: [{name: 'PCR', status: 'DISAGREES', value: 'PCR 0.67 call-heavy', why: 'disagrees with calls side'}]}}});
// T-400 server sizing block (risk_budget.idea_sizing field names), SIMULATED figures
// T-882 (owner 16 Oct 2026: no personal rules): lots that fit by the Kite cash only; no 1R, no capital cap, no R figures
const sizing = {fit: 'FITS', lots_that_fit: 43, lots_that_fit_by_risk: null, lots_that_fit_by_cash: 43, lots_that_fit_by_capital: null, binding: ['cash'],
  text: 'Lots that fit: 43 (by cash 43). Binding: cash.', loss_per_lot_at_stop: 1300, costs_per_lot: 62.7, slippage_per_lot: 70.2,
  loss_per_lot_all_in: 1432.9, loss_per_lot_all_in_r: null, worst_case_per_lot: 6512.4, worst_case_r: null, break_even_hit_rate_after_costs: 0.4861,
  break_even_hit_rate_before_costs: 0.4, break_even_target: 't1', one_lot_notional: 6500, one_r: null, one_r_available: null, capital_cap_rupees: null,
  unavailable: {}, notes: []};
// T-882: daily_budget.compute without a 1R: no daily budget, remaining, used % or 1R available; realised net, open risk
// and used stay facts
const riskDay = {daily_budget: null, daily_limit_r: null, one_r: null, realised_net: -1260.5, open_risk: 1724.28, used: 2984.78, remaining: null, used_pct: null,
  one_r_available: null, unavailable: {daily_budget: 'removed (T-882): no personal daily budget'}, legs: []};
const contract = (sym, type, extra = {}) => ({tradingsymbol: sym, option_type: type, lot_size: 65, underlying: 'NIFTY', strike: 25200, instrument_token: 9100, expiry: '2026-10-27', ...extra});
const qItem = (id, minAgo, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: `SIMULATED ${id}`, event_at: iso(minAgo), message: `SIMULATED idea ${id}`,
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: `i-${id}`, contract: contract(`NIFTY26OCT${id}CE`, 'CE', {display_name: `NIFTY OCT ${id} CE`}), detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED reason']}},
  risk_gate: {verdict: 'PASS', checks: [{name: 'premium_chase', label: 'Premium chase', status: 'PASS', limit: 10, unit: 'percent'},
    // T-852: as the live server sends it (no backtest statistics yet): informational, never a verdict
    {name: 'historical_expectancy', label: 'Historical expectancy', status: 'UNAVAILABLE', non_blocking: true, reason: 'no backtest statistics yet (SIMULATED)'}]},
  liquidity: {verdict: 'OK', bid: 101, ask: 101.5, as_of: iso(0.05), lot_size: 65, spread_pct: 0.5, volume_lots: 480, oi_lots: 5200, limits: {max_spread_pct: 2.5, min_volume_lots: 50, min_oi_lots: 500}},
  sizing, risk_day: riskDay, stop_check: {label: 'OK', text: 'Stop 20 pts = 1.20 ATR(15m): OK.'},
  time_facts: {plan_exit_at: iso(-60), minutes_to_plan_exit: 60, fo_close_at: '15:40', dte_calendar: 14, unavailable: {theta: 'IV unavailable: Greeks not computed'}},
  exposure: {status: 'NONE', related: []}, ...take(minAgo), ...over});
// T-2111: the server's take-or-watch verdict (orchestrator/ideas/desk_action.py); a fixture card is TAKE unless it says WATCH
const take = minAgo => ({desk_action: 'TAKE', why_take: 'Backtest +₹420/lot after costs · Risk checks pass · Liquid (spread 0.5 %) · Entry reached (101.50 ≥ 100.00) · Inside the entry window',
  risk_1_lot: {rupees: 1300, text: 'Risk 1 lot: ₹1,300 (costs and slippage in)'}, ready_since: iso(minAgo)});
const watchOnly = (reason, paper = '') => ({desk_action: 'WATCH', watch_reason: reason, why_take: undefined, risk_1_lot: undefined, ready_since: undefined, ...(paper ? {paper} : {})});
const pos = (i, minAgo, over = {}) => ({key: `p${i}`, position_id: `p${i}`, name: `SIMULATED NIFTY 13th w OCT ${25000 + i * 50} CE`, tradingsymbol: `NIFTY26O13${25000 + i * 50}CE`, exchange: 'NFO', kind: 'OPTION', side: 'BUY',
  underlying: 'NIFTY', quantity: 65, lots: 1, lot_size: 65, avg_price: 100, ltp: 110, pnl: 650, stop: 90, current_stop: 90, targets: [130], r_multiple_now: 1.0, opened_at: iso(minAgo), instrument_token: 4000 + i,
  quote_age_seconds: 3, quote_stale: false, verdict: {action: 'HOLD', headline: 'Hold (SIMULATED)'}, pnl_basis: 'FILLS_FIFO_V1', source: 'PERSONAL', alerts: [], ...over, ...withLevels(over)});
const DEFAULT_TARGETS = [130];
// T-1529: the Tracker always sends level_sources (personal_trades.py: mia = the row's current stop and its targets)
const withLevels = over => ('level_sources' in over ? {} : {level_sources: {mia: {source: 'MIA_RULE',
  stop: 'current_stop' in over ? over.current_stop : 'stop' in over ? over.stop : 90, targets: over.targets || DEFAULT_TARGETS}}});
function monitor() {
  const active = Array.from({length: 12}, (_, i) => pos(i, 200 - i * 10));
  if (extra) active.push(pos(20, 0));
  active.forEach(r => { r.ltp = 110 + (tick % 5); r.pnl = (r.ltp - r.avg_price) * 65; r.r_multiple_now = Math.round((r.ltp - r.avg_price) / 10 * 100) / 100; /* the Tracker's trade R (SIMULATED) */ r.quote_age_seconds = 2 + (tick % 4); });   // every poll changes figures
  if (t589) active.forEach(r => { r.quote_stale = true; r.quote_age_seconds = 2800; });   // after the close: every quote is old
  if (t612) active.push(pos(40, 30, {key: 'pLINK', position_id: 'pLINK', name: 'SIMULATED NIFTY OCT 25400 CE (from an idea)', tradingsymbol: 'NIFTY26OCT25400CE', source: 'MIA_IDEA',
    link: {link_id: 'LL', idea_id: 'i-link', basis: 'AUTO_SYMBOL', entered_at: iso(29)}, idea: {idea_id: 'i-link', name: 'SIMULATED NIFTY OCT 25400 CE', entry: 100, stop: 80, targets: [130], contract: contract('NIFTY26OCT25400CE', 'CE'), events: [{type: 'NEW_IDEA', at: iso(35)}]}}));
  if (t603) active.push(   // after the figure churn: the cash leg keeps its own price scale
    pos(30, 50, {key: 'pINFY', position_id: 'pINFY', name: 'SIMULATED INFY (cash)', tradingsymbol: 'INFY', exchange: 'NSE', kind: 'EQUITY', quantity: 10, lots: null, avg_price: 1500, ltp: 1512, pnl: 120, stop: 1480, current_stop: 1480, targets: [1540]}),
    pos(31, 40, {key: 'pSHORT', position_id: 'pSHORT', name: 'SIMULATED NIFTY 13th w OCT 25600 CE (short)', tradingsymbol: 'NIFTY26O1325600CE', quantity: -65, side: 'SELL', avg_price: 40, ltp: 36, pnl: 260, stop: 60, current_stop: 60, targets: [20]}));
  return {version: `v${tick}`, as_of: iso(0), config: {poll_seconds: 15, quote_stale_seconds: 120, closed_linger_seconds: 0},
    active, waiting: [{key: 'w1', link_id: 'L1', idea_id: 'i-w1', tradingsymbol: 'NIFTY26OCT25300CE', approved_at: iso(20), lapse_at: iso(-30), idea: {name: 'SIMULATED NIFTY OCT 25300 CE', entry: 90, stop: 70, targets: [110], events: [{type: 'ACTIVATED', at: iso(40)}]}}],
    queue: {items: [stagedIdea(qItem('25100', 5)), qItem('25150', 15, {liquidity: {verdict: 'OK', bid: 111, ask: 112, as_of: iso(0.05), lot_size: 65}}),
      ...(t603 ? [stockIdea('S1', 6, 'BUY'), stockIdea('S2', 8, 'SELL')] : []), ...(t603 && t603More ? [stockIdea('S3', 0.5, 'BUY')] : []),
      ...(approachDup ? [qItem('apdup', 3, {category: 'STOCK_IDEA', segment: 'STOCK', title: 'SIMULATED APPROACHING SBILIFE', risk_gate: {verdict: 'N/A', checks: []}, ...watchOnly('Entry not set yet: approaching its trigger 1,840.00'),
        payload: {symbol: 'SBILIFE', event_type: 'APPROACHING', price: 1850.5, idea_id: 'i-approach', contract: null, detail: {level: 1840, spot: 1850.5, distance_atr: 0.2}}})] : []),   // T-863
      ...(newIdea ? [qItem('25350', 0.5)] : []),   // T-586
      ...(dupIdea ? [qItem('25100b', 2, {payload: {...qItem('25100', 2).payload, idea_id: 'i-25100', event_type: 'ACTIVATED'}})] : []),   // T-856
      ...(t652 ? [qItem('PE652', 3, {payload: {...qItem('PE652', 3).payload, side: 'SELL', contract: contract('NIFTY26OCT25000PE', 'PE', {strike: 25000, display_name: 'NIFTY OCT 25000 PE'})}})] : [])],
      blocked: [qItem('25200', 10, {blocked_by: ['LIQUIDITY_THIN'], liquidity: {verdict: 'THIN', bid: 99, ask: 104, reasons: ['spread 5% above the 2.5% limit'], lot_size: 65},
        ...watchOnly('Spread too wide: 4.9 % (max 2.5 %)', 'If bought at the trigger: −₹65 / lot (paper) · entry 4.0 % passed · stop 23.1 % away · T1 25.0 % away')})],
      held: [qItem('25250', 12, {payload: {...qItem('25250', 12).payload, backtest_hold: {code: 'NEG_EXPECTANCY', reason: 'SIMULATED negative expectancy'}},
        ...watchOnly('Backtest held it: SIMULATED negative expectancy', 'If bought at the trigger: +₹97 / lot (paper) · entry 1.5 % passed · stop 21.2 % away · T1 28.1 % away')})],
      watch: [{event_id: 'W1', category: 'INDEX_PLAN', status: 'PENDING_APPROVAL', event_at: iso(200), payload: {symbol: 'NIFTY', event_type: 'WATCHLIST', bullish_above: 25300, bearish_below: 25000},
        ...watchOnly('Plan levels only: no entry yet')}],
      counts: {pending_by_segment: {FNO: 2, STOCK: 0}}},
    alerts: [{event_id: 'al-crit', event_at: iso(1), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'p3', tradingsymbol: 'NIFTY26O1325150CE', price: 89.5},
      {event_id: 'al-act', event_at: iso(2), event_type: 'TARGET_1_HIT', tier: 'action', category: 'PERSONAL_TRADE', position_id: 'p5', tradingsymbol: 'NIFTY26O1325250CE'},
      ...(t612 ? [{event_id: 'al-closed', event_at: iso(1.5), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', tradingsymbol: 'NIFTY26O1324900PE', price: 101.5}] : [])],
    alerts_policy: {enabled: true, group_window_seconds: 300, queue_visible_max: 7, sound_min_gap_seconds: 60, quiet_from: iso(600), quiet_until: iso(590)},
    alert_stats: {level: flood ? 'red' : 'green', current_window: flood ? 14 : 2, window_minutes: 10, flood, flood_threshold: 10, by_tier: {critical: 1, action: 1, info: 0}},
    closed_today: {count: 1, basis: 'gross, FIFO from fills', day: {realised: -1200, unrealised: 7800, basis: 'FILLS_FIFO_V1', entries_today: 13},
      items: [{key: 'x1', name: 'SIMULATED NIFTY 13th w OCT 24900 PE', tradingsymbol: 'NIFTY26O1324900PE', closed_at: iso(7), avg_price: 120, exit_price: 101.5, pnl: -1200}]}};
}
const history = () => ({items: Array.from({length: 80}, (_, i) => ({event_id: `h${i}`, status: i % 2 ? 'REJECTED' : 'LAPSED', category: 'OPTION_IDEA', segment: 'FNO', title: `SIMULATED decided ${i}`,
  event_at: iso(1 + i * 0.01), decided_at: iso(0.5 + i * 0.005), payload: {event_type: 'NEW_IDEA', idea_id: `ih${i}`, contract: contract(`NIFTY26OCTH${i}CE`, 'CE')}}))});
const schedule = {segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}, verified: true, new_alerts_allowed: true};
const candles = () => {
  const out = []; let t = Math.floor(T0 / 1000 / 300) * 300 - 80 * 300, p = 100;
  for (let i = 0; i < 80; i += 1) { const o = p, c = p + Math.sin(i / 5); out.push({time: t, open: o, high: Math.max(o, c) + 0.5, low: Math.min(o, c) - 0.5, close: c}); p = c; t += 300; }
  return {candles: out, vwap: [], markers: []};
};
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
// T-966: /__fixture/latency?ms=<JSON {path prefix: ms}> answers matching requests after that delay (live-like latencies for
// the time-to-filled case; the longest matching prefix wins; {} = none). `arrivals` records when each request arrived.
let latency = {};
const arrivals = [];
const latencyFor = path => Object.keys(latency).filter(k => path.startsWith(k)).sort((a, b) => b.length - a.length).map(k => latency[k])[0] || 0;
const server = http.createServer((req, res) => {
  const at = Date.now(), ms = req.url.startsWith('/__fixture/') ? 0 : latencyFor(req.url);
  arrivals.push({path: req.url, at});
  if (ms > 0) setTimeout(() => handle(req, res), ms); else handle(req, res);
});
function handle(req, res) {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  requests.push(p + u.search);
  if (p === '/__fixture/latency') { try { latency = JSON.parse(u.searchParams.get('ms') || '{}') || {}; } catch { latency = {}; } arrivals.length = 0; return json(res, {latency}); }
  // T-1645: the old Desk page and its files (index.html, desk-v2.js, the /__shell and /__frame stand-ins) are deleted; this
  // fixture is only the React Desk's SIMULATED backend now (the app's proxy sends /api/... here, mia/web/tests/e2e/support/react-desk.ts)
  if (p === '/__fixture/slowmon') { slowMonitor = u.searchParams.get('on') === '1'; return json(res, {slowMonitor}); }
  if (p === '/__fixture/t603') { t603 = u.searchParams.get('on') === '1'; t603More = u.searchParams.get('more') === '1'; return json(res, {t603, t603More}); }
  if (p === '/__fixture/t612') { t612 = u.searchParams.get('on') === '1'; return json(res, {t612}); }
  if (p === '/__fixture/t652') { t652 = u.searchParams.get('on') === '1'; return json(res, {t652}); }
  if (p === '/__fixture/approachdup') { approachDup = u.searchParams.get('on') === '1'; return json(res, {approachDup}); }
  if (p === '/__fixture/sse') {
    sseMode = u.searchParams.get('mode') || 'off';
    if (sseMode !== 'on') { for (const c of sseClients) c.end(); sseClients.clear(); }
    return json(res, {sseMode, connects: sseConnects, open: sseClients.size});
  }
  if (p === '/__fixture/newidea') {
    newIdea = u.searchParams.get('on') === '1';
    let sent = 0;
    if (newIdea && u.searchParams.get('push') === '1') {
      sseSeq += 1;
      const frame = [`id: f586-${sseSeq}`, 'event: change',
        `data: ${JSON.stringify({type: 'new_idea', ids: ['i-25350'], seq: sseSeq, epoch: 'f586', at: iso(0), schema: 1, status: 'ACTIVE'})}`, '', ''].join('\n');
      // T-1380: as the server does, the raw hint is followed by monitor_changed once the /monitor snapshot was rebuilt
      // (the desk re-reads /monitor on that event only)
      sseSeq += 1;
      const rebuilt = [`id: f586-${sseSeq}`, 'event: change',
        `data: ${JSON.stringify({type: 'monitor_changed', ids: ['live:all'], seq: sseSeq, epoch: 'f586', at: iso(0), schema: 1, version: `f1380-${sseSeq}`, segment: 'all'})}`, '', ''].join('\n');
      for (const c of sseClients) { c.write(frame + rebuilt); sent += 1; }
    }
    return json(res, {newIdea, sent});
  }
  if (p === '/api/orchestrator/events' && sseMode !== 'off') {
    sseConnects += 1;
    if (sseMode === 'down') return json(res, {detail: 'SIMULATED stream down'}, 503);
    res.writeHead(200, {'content-type': 'text/event-stream', 'cache-control': 'no-cache', connection: 'keep-alive'});
    res.write(': connected\n\n');
    sseClients.add(res); req.on('close', () => sseClients.delete(res));
    return;
  }
  if (p === '/__fixture/dupidea') { dupIdea = u.searchParams.get('on') === '1'; return json(res, {dupIdea}); }
  if (p === '/__fixture/acks') { acks.clear(); return json(res, {acks: 0}); }
  if (p === '/__fixture/familyevidence') { familyEvidenceMode = u.searchParams.get('mode') || 'ok'; return json(res, {familyEvidenceMode}); }
  if (p === '/api/orchestrator/family-evidence') return familyEvidenceMode === 'fail' ? json(res, {detail: 'Family evidence unavailable (SIMULATED)'}, 503) : json(res, familyEvidence());
  if (p === '/__fixture/extra') { extra = u.searchParams.get('on') === '1'; return json(res, {extra}); }
  if (p === '/api/orchestrator/monitor') {
    tick += 1;
    const body = () => (quoteFeed ? {...monitor(), quote_feed: quoteFeed} : monitor());
    const send = () => json(res, u.searchParams.get('view') === 'desk' ? deskView(body()) : body());
    if (slowMonitor) return setTimeout(send, 2500);
    return send();
  }
  if (p === '/__fixture/quotefeed') {
    const st = u.searchParams.get('state');
    quoteFeed = st ? {state: st, token_state: 'EXPIRED', detail: 'Kite session expired: log in to Kite again after 07:35 IST'} : null;
    return json(res, {quoteFeed});
  }
  if (p === '/__fixture/detail') { detailMode = u.searchParams.get('mode') || 'ok'; detailCalls.length = 0; return json(res, {detailMode}); }
  const detailMatch = req.method === 'GET' && /^\/api\/orchestrator\/inbox\/([^/]+)$/.exec(p);
  if (detailMatch) {
    const id = decodeURIComponent(detailMatch[1]);
    detailCalls.push(id);
    if (detailMode === 'fail') return json(res, {detail: 'SIMULATED detail failure'}, 503);
    const q = monitor().queue, item = [...q.items, ...(q.blocked || []), ...(q.held || [])].find(i => i.event_id === id);
    const send = () => (item ? json(res, item) : json(res, {detail: 'Not Found'}, 404));
    return detailMode === 'slow' ? setTimeout(send, 1500) : send();
  }
  if (p === '/api/orchestrator/picks') return json(res, {picks: [1, 2, 3, 4, 5].map(s => ({slot: s, symbol: `SIMSTK${s}`, side: 'BUY', status: 'WATCHING', trigger: {kind: '20D_HIGH', level: 100 + s}, levels: {entry: 101 + s, stop: 95, targets: [110]}, distance_pct: 0.4 * s}))});
  if (p === '/api/orchestrator/observed-signals') return json(res, {family_status: 'UNPROVEN', counts: {total: 2}, signals: [{signal_id: 'o1', symbol: 'NIFTY', side: 'CE', state: 'RUNNING', triggered_at: iso(40), entry: 25150, stop: 25100, targets: [25200]}]});
  if (p === '/api/orchestrator/premarket-plan') return json(res, {session: 'SIMULATED', as_of: iso(300), backdrop: {indices: {NIFTY: {spot: 25184.3}}, regime: {canonical: 'TREND_UP', confidence: 'MODERATE'}, india_vix: {value: 12.84}}, calendar: {fno_ban: []}, checklist: [], risk: {words: 'Kite start-of-day cash Rs 300,000. No personal risk percent or daily budget (T-882, SIMULATED)'}, session_plan: sessionPlan()});
  // 9 Oct 2026: GET /api/orchestrator/desk/watch (desk_watch_router.py shape), SIMULATED; the row count and ages change on
  // every call so the CLS loop below proves the fixed-height panel never moves the desk
  if (p === '/__fixture/t1220') { t1220 = u.searchParams.get('on') === '1'; t1220Closed = u.searchParams.get('window') === 'closed'; return json(res, {t1220, t1220Closed}); }
  if (p === '/api/orchestrator/desk/watch') {
    watchTick += 1;
    const body = deskWatch(watchTick);
    if (t1220) { body.tracking = trackingBlock(); if (t1220Closed) body.watchlist = {available: true, shown: false, reason: 'shown 08:00–15:00 IST', rows: []}; }
    return json(res, body);
  }
  // T-1559: GET /api/orchestrator/market-context (market_context.py shape). Default off: no route (404), as before.
  // /__fixture/marketctx?mode=unavailable answers {available: false, NO_OPTION_DATA} at once (KALYANKJIL live, 29 ms);
  // mode=hang never answers (held until the mode changes). marketCtxCalls counts the reads.
  if (p === '/__fixture/marketctx') { marketCtx = u.searchParams.get('mode') || 'off'; heldCtx.splice(0).forEach(r => r.destroy()); marketCtxCalls = 0; return json(res, {marketCtx}); }
  if (p === '/api/orchestrator/market-context' && marketCtx !== 'off') {
    marketCtxCalls += 1;
    if (marketCtx === 'hang') { heldCtx.push(res); return; }
    return json(res, {symbol: u.searchParams.get('symbol'), available: false, reason: 'NO_OPTION_DATA'});
  }
  if (p === '/__fixture/marketctx-calls') return json(res, {calls: marketCtxCalls});
  if (p === '/__fixture/niftyctx') { niftyCtx = u.searchParams.get('mode') || 'ok'; return json(res, {niftyCtx}); }
  if (p === '/__fixture/t589') { t589 = u.searchParams.get('on') === '1'; return json(res, {t589}); }
  if (p === '/api/orchestrator/nifty-context') return niftyCtx === 'ok' ? json(res, t589 ? {...niftyContext(), as_of: iso(47), age_seconds: 2820, stale: true} : niftyContext()) : json(res, {detail: 'Not Found'}, 404);
  if (p === '/__fixture/session') { sessionMode = u.searchParams.get('mode') || 'LIVE'; sessionCloses = u.searchParams.get('closes') ? Number(u.searchParams.get('closes')) : null; sessionLabel = u.searchParams.get('label'); return json(res, {sessionMode}); }
  if (p === '/api/orchestrator/session/mode') return json(res, sessionMode === 'CLOSED'
    ? {mode: 'CLOSED', label: 'Closed', session: 'CLOSED', calendar_verified: true, schedule}
    : {mode: sessionMode, label: sessionLabel || 'In session', session: 'ACTIVE', calendar_verified: true, closes_in_seconds: sessionCloses ?? 3 * 3600, schedule});
  if (p === '/__fixture/cap') { capValue = u.searchParams.get('v') ? Number(u.searchParams.get('v')) : null; return json(res, {capValue}); }
  if (p === '/__fixture/flood') { flood = u.searchParams.get('on') === '1'; return json(res, {flood}); }
  // T-400 payloads (risk_budget.build_budget / daily_budget.compute field names), SIMULATED
  // T-882: build_budget has no 1R, risk percent, daily budget or capital cap (each "removed"); base and live cash are facts
  if (p === '/api/orchestrator/risk-budget') return json(res, {one_r: null, risk_pct: null, equity: 300000, equity_source: 'KITE_START_OF_DAY', equity_as_of: iso(150), live_cash: 285000,
    daily_limit_r: null, daily_budget_rupees: null, daily_budget_pct_of_base: null, max_capital_per_trade_rupees: null, max_capital_per_trade_pct: null,
    confirmed: false, enforced: false, recommended: {}, your_setting: {},
    unavailable: Object.fromEntries(['risk_pct', 'daily_limit_r', 'max_capital_per_trade_pct', 'one_r', 'daily_budget_rupees', 'max_capital_per_trade_rupees']
      .map(k => [k, 'removed (T-882): no personal rule; no SEBI / NSE / broker source sets a risk percent, daily budget or capital cap, so sizing shows facts only']))});
  // T-531 D8: the long UNAVAILABLE budget pill (risk_day.unavailable.used names the position), SIMULATED
  if (p === '/__fixture/riskday') { riskDayMode = u.searchParams.get('mode') || 'ok'; return json(res, {riskDayMode}); }
  if (p === '/api/orchestrator/risk-day') return json(res, riskDayMode === 'unavailable' ? {...riskDay, used: null, used_pct: null, remaining: null, open_risk: null,
    unavailable: {used: 'no stop set on SIMULATED NIFTY 13th w OCT 25150 CE, so its open risk cannot be priced'}} : riskDay);
  if (p === '/__fixture/sessionplan') { sessionPlanState = u.searchParams.get('state') || 'PENDING'; return json(res, {sessionPlanState}); }
  if (p === '/__fixture/backtest') { backtestState = u.searchParams.get('state') || 'CURRENT'; return json(res, {backtestState}); }
  // 8 Oct 2026 (user decisions): the desk day policy (SIMULATED shortlist; the values mirror alerts.yaml)
  if (p === '/api/orchestrator/desk/day-policy') return json(res, {today: IST_DAY, new_idea_sound: {mode: 'top_ranked', until_ist: '14:45', summary_from_ist: '15:45', valid: true, reason: null},
    ranking: {available: true, top_n: 6, source: 'SIMULATED scan', buy: [{symbol: 'NIFTY', rank: 1}], sell: []}, calendar: {available: true, holidays: ['2026-10-20'], years: [2026], verified_on: '2026-10-02', sources: []},
    session: {trading_day: true}, note: 'SIMULATED fixture',
    // T-978: orchestrator/backtest_freshness.py shapes (SIMULATED)
    backtest_results: backtestState === 'STALE' ? {state: 'STALE', stale: true, covered_through: '2026-10-15', expected_session: '2026-10-16',
      message: "Backtest results are from Thu 15 Oct 2026; last night's run did not finish (expected results through Fri 16 Oct 2026). Night jobs: no night job ran for Fri 16 Oct 2026 yet (the PC may have been asleep or off)."}
      : backtestState === 'UNAVAILABLE' ? {state: 'UNAVAILABLE', stale: true, covered_through: null, message: 'Backtest results unavailable: no gate cache at SIMULATED. Backtest evidence on ideas is not current.'}
      : {state: 'CURRENT', stale: false, covered_through: '2026-10-16', expected_session: '2026-10-16', message: 'Backtest results are current (through Fri 16 Oct 2026).'}});
  // 9 Oct 2026: desk AI assistant routes (desk_ai_router.py shapes), SIMULATED text
  if (p === '/api/orchestrator/desk/ai/explain') return json(res, {available: true, ai: true, provider: 'SIMULATED model via AIAD (local model)', label: 'AI-written - please verify.',
    text: 'Why it fired: SIMULATED rule reason. What to check: the stop at 70. Data quality: SIMULATED fixture.'});
  if (p === '/api/orchestrator/desk/ai/ask') return json(res, {available: true, ai: true, provider: 'SIMULATED model via AIAD (local model)', text: 'SIMULATED answer from the evidence.'});
  if (p === '/api/orchestrator/ui-prefs/alert-cap') return json(res, {value: capValue, choices: [1, 5, 10, 20]});
  if (p === '/api/orchestrator/alerts/history') return json(res, {count: 2, by_tier: {critical: 1, action: 1, info: 0}, items: [
    {event_id: 'al-crit', event_at: iso(1), tier: 'critical', event_type: 'STOP_HIT', tradingsymbol: 'NIFTY26O1325150CE', shown: true, summary: 'SIMULATED stop'},
    {event_id: 'al-act', event_at: iso(2), tier: 'action', event_type: 'TARGET_1_HIT', tradingsymbol: 'NIFTY26O1325250CE', shown: true, summary: 'SIMULATED target'}]});
  if (p === '/api/orchestrator/alerts/history/marks') return json(res, {ok: true});
  if (p === '/api/orchestrator/session-outcomes') return json(res, {session: 'SIMULATED', as_of: iso(0), note: 'SIMULATED fixture', summary: {counts: {triggered: 1, t1_before_stop: 1, entered: 1}, win_rate: 1, net_rupees_1_lot: 900, rupees_known: 1, by_family: {ORB: {t1: 1, stop_first: 0, expired: 0, open: 0}}, by_reason: {}, excluded_from_live: {SIMULATED: 1}},
    items: [{idea_id: 'oc1', tradingsymbol: 'NIFTY26OCT25100CE', symbol: 'NIFTY', family: 'ORB', entry: 100, stop: 80, targets: [130], outcome: 'T1_BEFORE_STOP', r_multiple: 1.5, net_rupees_1_lot: 900, gross_rupees_1_lot: 950, costs_rupees_1_lot: 50, provenance: 'SIMULATED', entry_at: iso(90)}]});
  // T-1607: Review › Diagnostics (decision audit trail), Markets (entry alerts), Operations and Day replay (SIMULATED)
  if (p === '/api/orchestrator/history') return json(res, {items: [
    {decision_id: 'SIM-d2', created_at: iso(5), decision: 'CONTEXT', data_confidence: 'HIGH', data_conflict: false, reasons: ['SIMULATED EMA stack bullish', 'SIMULATED above VWAP'], methodology_version: 'sim-1'},
    {decision_id: 'SIM-d1', created_at: iso(20), decision: 'NO_TRADE', data_confidence: 'PARTIAL', data_conflict: true, reasons: ['SIMULATED providers disagree'], methodology_version: 'sim-1'}], limit: 20, offset: 0, view: 'list'});
  if (p === '/__fixture/entries') { entries = u.searchParams.get('on') === '1'; return json(res, {entries}); }
  // off by default: only the specs that check entry alerts turn it on
  if (p === '/api/orchestrator/history/latest') return json(res, {latest_id: entries ? 'SIM-e1' : null, poll_seconds: 30, items: !entries ? [] : [
    {decision_id: 'SIM-e1', created_at: iso(12), decision: 'ALERT_CE', mode: 'PAPER', risk: {status: 'ALLOWED'},
      trade_setup: {provider_symbol: 'NIFTY26OCT25200CE', display_name: 'SIMULATED NIFTY 28 OCT 25200 CE', underlying: 'NIFTY', option_type: 'CE', strike: 25200, expiry: '2026-10-28',
        entry_trigger_level: 25210, underlying_invalidation: 25120, instrument_token: 111}},
    {decision_id: 'SIM-e0', created_at: iso(40), decision: 'CONTEXT', mode: 'SHADOW', risk: {status: 'ALLOWED'}, trade_setup: null}]});   // T-1607
  if (p === '/api/orchestrator/release') return json(res, {mode: 'SHADOW', status: 'BLOCKED', sample: {market_session: 'ACTIVE'}, observation: {status: 'OBSERVING', detail: 'SIMULATED observation'},
    gates: [{code: 'MARKET_DATA_FRESH', passed: true, detail: 'SIMULATED quotes fresh'}, {code: 'SESSION_SIGN_OFF', passed: false, detail: 'SIMULATED owner sign-off missing'}], warning: 'SIMULATED: no alert is released.'});
  if (p === '/api/orchestrator/health') return json(res, {orchestrator: 'healthy', server: 'healthy', insight: 'disabled', tracker: 'unavailable'});
  if (p === '/api/orchestrator/batch-health') return json(res, {alerts: [{severity: 'WARNING', job: 'SIMULATED bhavcopy', at: iso(600), attempts: 2, message: 'SIMULATED source late'}]});
  if (p === '/api/operations/summary') return json(res, {latest_batch: {services: [{service: 'decisions', status: 'UP', probe_ms: 12, runtime: {working_set_bytes: 104857600}, cpu_percent_one_core: 3}, {service: 'notifier', status: 'NOT_DEPLOYED'}]},
    request_metrics: {decisions: {sample_size: 40, p50_ms: 5, p95_ms: 30, p99_ms: 60, errors: 0}}});
  if (p === '/api/operations/events') return json(res, {items: [{at: iso(1), service: 'decisions', path: '/monitor', ms: 6, status: 200}]});
  if (p === '/api/orchestrator/replay/kite' && req.method === 'POST') {
    const bar = (m, o) => ({timestamp: new Date(Date.parse('2026-10-23T03:45:00Z') + m * 60000).toISOString(), spot: o + 2, regime: 'TREND_UP', trade_eligibility: 'CONTEXT_ONLY', blocks: ['SIMULATED option history'],
      broader_context: {'15m': {trend: 'UP'}}, recorded_decisions: m === 10 ? [{decision: 'CONTEXT'}] : [],
      candle: {open_time: new Date(Date.parse('2026-10-23T03:45:00Z') + m * 60000).toISOString(), open: o, high: o + 5, low: o - 3, close: o + 2}});
    return json(res, {session_date: '2026-10-23', timeline: [bar(0, 25100), bar(5, 25102), bar(10, 25104), bar(15, 25106)],
      summary: {candles_replayed: 4, recorded_alerts: 1}, limitations: ['SIMULATED candles.']});
  }
  if (p === '/api/operations/batch' && req.method === 'POST') { posts.push({path: p}); return json(res, {ok: true}); }   // T-1607 (SIMULATED)
  // T-1850: one OPEN alert candidate (REPLAY / SIMULATED) whose Approve is refused until the forward paper track exists;
  // a decision POST is recorded in posts
  if (p === '/api/orchestrator/alert-review/candidates') return json(res, {label: 'REPLAY / SIMULATED', decisions: [],
    note: 'Approve records your decision only; the change then goes through a ticket, the gate and a deploy.',
    candidates: [{evaluation_id: 'WICK_ACTIVATION:activation_filters.close_beyond_range_bars=2@2026-10-25T02:00:00+00:00', candidate_id: 'WICK_ACTIVATION:activation_filters.close_beyond_range_bars=2',
      tag: 'WICK_ACTIVATION', param: 'activation_filters.close_beyond_range_bars', value: 2, evaluated_at: '2026-10-25T02:00:00+00:00', holdout_trades: 64,
      result: {development: {current: {trades: 300, expectancy_rupees: -120}, candidate: {trades: 240, expectancy_rupees: 35}},
        holdout: {current: {trades: 80, expectancy_rupees: -90}, candidate: {trades: 64, expectancy_rupees: 22}}},
      approve_allowed: false, approve_blocked_reason: 'FORWARD_TRACK_MISSING: no forward paper track on live sessions yet (phase 3)'}]});
  if (p === '/api/orchestrator/alert-review/decisions' && req.method === 'POST') {
    let body = ''; req.on('data', c => { body += c; });
    req.on('end', () => { const b = JSON.parse(body || '{}'); posts.push({path: p, ...b}); json(res, {ok: true, decision: {...b, decided_at: iso(0)}}); });
    return;
  }
  if (p === '/__fixture/testday') { testDayFreeze = u.searchParams.get('freeze') === '1'; testDayRuns = [TEST_DAY_DONE]; return json(res, {testDayFreeze}); }
  if (p === '/api/orchestrator/test-day/runs' && req.method === 'POST') {
    let body = ''; req.on('data', c => { body += c; });
    req.on('end', () => {
      const session = JSON.parse(body || '{}').session;
      posts.push({path: p, session});
      const run = {run_id: `${session}_20261022T140000Z`, session, state: 'QUEUED', requested_at: iso(0), label: 'TEST / HISTORICAL REPLAY (SIMULATED)'};
      testDayRuns = [run, ...testDayRuns];
      json(res, run, 202);
    });
    return;
  }
  if (p === '/api/orchestrator/test-day/runs') return json(res, {label: 'TEST / HISTORICAL REPLAY (SIMULATED)', test: true, configured: true, runs: testDayRuns,
    days: ['2026-10-22', '2026-10-21'], freeze: {held: testDayFreeze, start: '08:15', end: '15:45', day_state: 'OPEN', note: ''}});
  if (p === `/api/orchestrator/test-day/runs/${TEST_DAY_DONE.run_id}/desk`) {
    const at = Date.parse(u.searchParams.get('at') || '');
    const row = (id, hm) => qItem(id, 0, {test: true, received_at: `2026-10-22T${hm}:00+05:30`, event_at: `2026-10-22T${hm}:00+05:30`});
    const items = [at >= Date.parse('2026-10-22T09:20:00+05:30') ? row('TD1', '09:20') : null, at >= Date.parse('2026-10-22T09:30:00+05:30') ? row('TD2', '09:30') : null].filter(Boolean);
    return json(res, {mode: 'REPLAY', test: true, label: 'TEST / HISTORICAL REPLAY (SIMULATED)', run_id: TEST_DAY_DONE.run_id, session: '2026-10-22', at: u.searchParams.get('at'), items});
  }
  if (p === '/api/orchestrator/signal-engine') return json(res, {health: {status: 'READY', last_tick_age_s: 1.2, symbols: {ticking: 50, subscribed: 50}, signals_today: {observed: 1, submitted: 0}, mode: 'observe'},
    signals: {mode: 'observe', signals: [{bar_open: iso(30), symbol: 'NIFTY', side: 'CE', status: 'observed', trigger_close: 25150, invalidation: 25100, signal_id: 's1', conditions: [{id: 'c1', label: 'SIMULATED condition', ok: true}]}]}});
  if (p === '/api/orchestrator/scanner') return json(res, {as_of: iso(0.1), session_open: true, ticking: 2, universe: 2, counts: {rising: 1, falling: 1}, thresholds: {min_move_pct: 1, strong_move_pct: 3, gap_min_pct: 0.5, orb_minutes: 15, top_n: 10},
    rising: [{symbol: 'SIMSTK1', ltp: 101, change_pct: 1.2, gap_pct: 0.3, pdh: 100.5, pdl: 98, tag: 'BREAKOUT_PDH', tags: ['BREAKOUT_PDH'], rel_volume: 1.4}], falling: [{symbol: 'SIMSTK2', ltp: 95, change_pct: -1.5, pdh: 99, pdl: 96, tag: 'BREAKDOWN_PDL'}]});
  if (p.startsWith('/api/orchestrator/indicators/')) return json(res, {symbol: 'SIMSTK1', as_of: iso(0.1), price: {ltp: 101}, tf: {'5m': {close: 101, rsi14: 61.2}}, rules: {ce: {state: 'WATCH', conditions: [{id: 'x', label: 'SIMULATED', ok: false}]}}});
  if (p === '/api/orchestrator/ideas/top') return json(res, {stocks: {buy: [], sell: []}});
  if (p === '/api/orchestrator/ideas') return json(res, {items: t612 ? [paperIdea(),
    {idea_id: 'i-link', status: 'ACTIVE', symbol: 'NIFTY', kind: 'OPTION', entry_at: iso(34), events: [{type: 'NEW_IDEA', at: iso(35)}]},
    {idea_id: 'i-w1', status: 'ACTIVE', symbol: 'NIFTY', kind: 'OPTION', entry_at: iso(39), events: [{type: 'ACTIVATED', at: iso(40)}]},
    // T-863: as staged.py stores an APPROACHING idea: entry and stop 0.0, the trigger level in the event detail
    {idea_id: 'i-approach', status: 'APPROACHING', symbol: 'SBILIFE', entry: 0, stop: 0, events: [{type: 'APPROACHING', at: iso(12), detail: {level: 1840, spot: 1850.5}}]},
    {idea_id: 'i-watch', status: 'WATCHLIST', symbol: 'DABUR', events: [{type: 'WATCHLIST', at: iso(22)}]}] : []});
  if (p === '/api/orchestrator/ideas/config') return json(res, {risk_limits: {mode: 'SHADOW', idea_gate: {mode: 'enforce', min_override_chars: 10, non_overridable_checks: ['fo_ban']}}, backtest_gate: {mode: 'shadow', allow_override: false}});
  if (p === '/api/orchestrator/inbox') return json(res, u.searchParams.get('view') === 'queue' ? {items: []} : history());
  if (p === '/api/orchestrator/test-mode') return json(res, {enabled: true, active: true, label: 'TEST / HISTORICAL REPLAY (SIMULATED)', replay: {default_sessions: ['2026-10-05']}});
  if (p === '/api/orchestrator/alerts/acks') return json(res, {as_of: iso(0), snooze_minutes: [5, 15], acks: [...acks.values()]});
  if (p === '/api/orchestrator/alerts/ack' || p === '/api/orchestrator/alerts/snooze' || /\/inbox\/.+\/(approve|reject)$/.test(p)) {
    let body = ''; req.on('data', c => { body += c; });
    req.on('end', () => { const b = JSON.parse(body || '{}'); posts.push({path: p, ...b}); if (p.endsWith('/ack')) acks.set(b.key, {key: b.key, kind: b.kind, acked: true, snoozed: false}); json(res, {ok: true, status: 'APPROVED'}); });
    return;
  }
  const processMatch = /^\/api\/orchestrator\/ideas\/([^/]+)\/process$/.exec(p);
  if (processMatch) {
    const id = decodeURIComponent(processMatch[1]);
    if (req.method === 'GET') return json(res, {idea_id: id, mode: 'LIVE', notes: processNotes.get(id) || [], ...PROCESS_VOCAB});
    let body = ''; req.on('data', c => { body += c; });
    req.on('end', () => {
      const b = JSON.parse(body || '{}');
      posts.push({path: p, ...b});
      if (b.failure_code != null && !PROCESS_VOCAB.failure_codes.includes(b.failure_code)) return json(res, {detail: `failure_code must be one of ${PROCESS_VOCAB.failure_codes.join(', ')} (05 §11.4)`}, 422);
      if (b.followed_plan === false && !String(b.rule_broken || '').trim()) return json(res, {detail: 'say which rule was broken when the plan was not followed'}, 422);
      const note = {recorded_at: new Date(T0).toISOString(), followed_plan: b.followed_plan ?? null, rule_broken: b.rule_broken || null,
        failure_code: b.failure_code || null, note: b.note || null, mood: b.mood || null};
      processNotes.set(id, [...(processNotes.get(id) || []), note]);
      json(res, {entry_id: processNotes.get(id).length, idea_id: id, mode: 'live', ...note});
    });
    return;
  }
  // the old layout's auto-watch and personal charts: in v2 they must not start any candle request
  if (p === '/api/orchestrator/watch/catalogue') return json(res, {indices: [{symbol: 'NIFTY 50', instrument_token: 256265}], stocks: [], option_underlyings: ['NIFTY'], membership: {quality: 'SIMULATED'}});
  // T-647: Review › Your closed trades reads the T-620 per-leg P&L contract on each /personal/closed item (as
  // personal_closed_router.py passes it: contract keys + closed_aliases). SIMULATED carried leg: realised (today's part) 200,
  // contract gross since entry 260, charges 30, net 230 (naive realised − charges would be 170); a second leg from a Tracker
  // without the contract (orchestrator/pnl_contract.py contract_of: null + reason). No instrument_token: no chart request.
  if (p === '/api/orchestrator/personal/closed') {
    const noC = 'this Trade Tracker build sends no P&L contract (T-620); figure unknown';
    const leg = (id, name, extra) => ({id, tradingsymbol: name.replace(/\W/g, ''), display_name: name, side: 'BUY', quantity: 65, lot_size: 65, status: 'CLOSED',
      avg_price: 100, exit_price: 104, realised: 200, opened_at: iso(1500), closed_at: iso(20), carried: true, levels: {stop: 90, targets: [130]},
      risk_inputs: {charges: 12, charges_scope: 'TODAY_ONLY'}, events: [], ...extra});
    return json(res, {as_of: iso(0), date: new Date(T0).toISOString().slice(0, 10), available: true, reason: null,
      plan_exit: {last_exit_ist: '15:15', enabled: true, source: 'config/early_exit.yaml time_stop.last_exit_ist', reason: null},
      items: [leg('c647', 'SIMULATED NIFTY CONTRACT 25000 CE', {pnl_contract: 'TRACKER_PNL_CONTRACT_V1', pnl_status: 'CLOSED', charges_source: 'MIA_ESTIMATE_COSTS_YAML',
        gross_since_entry: 260, gross_since_entry_basis: 'SINCE_ENTRY_FILLS_FIFO_V1', gross_since_entry_reason: null,
        charges_since_entry: 30, charges_since_entry_basis: 'EXECUTED_ORDERS', charges_since_entry_reason: null,
        net_since_entry: 230, net_since_entry_basis: 'net_since_entry = gross_since_entry - charges_since_entry (closed leg)', net_since_entry_reason: null,
        gross_pnl: 260, net_pnl: 230, net_pnl_reason: null, charges: 30, charges_reason: null}),
      leg('n647', 'SIMULATED NIFTY NOCONTRACT 25100 CE', {pnl_contract: null, gross_since_entry: null, charges_since_entry: null, net_since_entry: null,
        gross_since_entry_reason: noC, charges_since_entry_reason: noC, net_since_entry_reason: noC, gross_pnl: null, net_pnl: null, net_pnl_reason: noC, charges: null, charges_reason: noC})]});
  }
  if (p === '/api/orchestrator/personal/positions') return json(res, {items: [{id: 'p0', instrument_token: 4000, tradingsymbol: 'NIFTY26O1325000CE', side: 'BUY', quantity: 65, avg_price: 100}]});
  if (p === '/api/orchestrator/watch/chart' || p.endsWith('/chart')) return json(res, candles());
  json(res, {detail: 'fixture: not found', items: []}, 404);
}


return {server, posts, requests, detailCalls, arrivals, resetAcks() { acks = new Map(); }};
}
module.exports = {createServer, T0, istAt, iso};
