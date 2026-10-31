// T-1402: SIMULATED Trade Tracker, risk-day and Kite holdings payloads for Trades › Today / History / Holdings on the one
// layout, on top of the shell fixtures (support/shell-fixtures mockShell answers the shell's reads). Shapes follow the
// real payloads (trade_tracker/fills_basis.py day block, orchestrator/guardrails.py loss pattern). Every name says
// SIMULATED; no live personal P&L is ever read.
import type {Page, Request} from '@playwright/test';
import {SHELL_NOW, RISK_DAY, mockShell} from './shell-fixtures';

export const NOW = SHELL_NOW;   // Fri 23 Oct 2026 12:03 IST, in session
const iso = (msAgo: number) => new Date(NOW.getTime() - msAgo).toISOString();
const at = (hms: string, day = '2026-10-23') => new Date(`${day}T${hms}+05:30`).toISOString();

const open = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  id, status: 'OPEN', tradingsymbol: `${name.replace(/\W/g, '')}SIM`, display_name: `${name} (SIMULATED)`, underlying: name.split(' ')[0], option_type: 'PE',
  kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 1500, lots: 3, lot_size: 500, max_quantity: 1500, avg_price: 6.6,
  ltp: 6.87, pnl: 405, unrealised: 405, gross_since_entry: 405, gross_since_entry_basis: 'Kite mark × quantity', realised: 0, pnl_pct: 4.1,
  opened_at: at('11:20:00'),
  levels: {status: 'AVAILABLE', stop: 4.05, targets: [8.7, 10.85, 13.3], underlying_invalidation: 520, method: 'atr', config_version: 'levels-v3'},
  risk_now: {stop: 4.05, stop_source: 'MIA_RULE', risk_at_stop: 3825, risk_at_stop_r: 0.9, r_multiple_now: 0.1},
  broker_gtt: {status: 'AVAILABLE', triggers: [{label: 'STOP_TRIGGER', trigger: 5, price: 4.9, quantity: 1500, covers_position: true}]},
  events: [{type: 'POSITION_OPENED', at: at('11:20:00'), price: 6.6}],
  ...extra,
});
export const OPEN_A = open('O1', 'KALYANKJIL OCT 530 PE');
export const OPEN_B = open('O2', 'AXISBANK NOV 1200 PE', {avg_price: 23.5, ltp: 23.1, pnl: -625, unrealised: -625, gross_since_entry: -625, lot_size: 625, quantity: 625, lots: 1,
  risk_now: {stop: null, stop_source: null, risk_at_stop: null}, levels: {status: 'UNAVAILABLE', stop: null, targets: [], reasons: ['Orchestrator levels unreachable (simulated)']},
  broker_gtt: null, events: []});
export const closedLeg = (i: number, day = '2026-10-23', net = 2930.5) => ({
  id: `C${i}`, status: 'CLOSED', tradingsymbol: `FEDERALBNK26OCT${200 + i}CE`, display_name: `FEDERALBNK OCT ${200 + i} CE (SIMULATED)`, underlying: 'FEDERALBNK', option_type: 'CE', kind: 'OPTION',
  exchange: 'NFO', product: 'MIS', side: 'BUY', entry_at: at('10:02:00', day), exit_at: at('10:40:00', day), entry_price: 4.5, exit_price: 5.1,
  quantity: 5000, lots: 1, lot_size: 5000,
  gross_since_entry: net + 69.5, gross_since_entry_basis: 'FIFO fills, before charges', charges_since_entry: 69.5, charges_since_entry_basis: 'costs.yaml',
  net_since_entry: net, net_since_entry_basis: 'gross − charges', pnl_today: net + 69.5, pnl_today_basis: 'exit-day FIFO fills', charges_today: 69.5,
  charges_today_basis: 'today orders', net_today: net, net_today_basis: 'pnl_today − charges_today', r_gross: 1.2, r_net: 1.17, r_multiple: 1.2,
  stop: 4.0, stop_source: 'MIA_RULE', outcome: 'T1_BEFORE_STOP', events: ['TARGET_1_HIT'], hold_minutes: 38,
  levels_at_entry: {stop: 4.0, targets: [5.1, 5.6], method: 'atr', config_version: 'levels-v3'},
  review: closedReviewOf(net < -5000),
});
// T-1525: the Tracker's rule review of a closed leg (trade_tracker/personal_trades.py closed_rule_review), as it sends it.
// The big loser's review says its exit went past the stop; the page shows these checks and judges no rule itself.
function closedReviewOf(slipped: boolean) {
  const check = (id: string, label: string, status: string, detail: string) => ({id, label, status, detail});
  return {verdict: slipped ? 'RULES_BROKEN' : 'PARTLY_CHECKED', broken: slipped ? ['exitStop'] : [],
    learn: slipped ? 'Exit past the stop cost ₹1,500.00 (0.50 trade R): exit with a limit order when the stop is reached.' : 'Nothing broken.',
    checks: [check('stop', 'Stop recorded at entry', 'KEPT', 'rule stop 4.00'),
      check('window', 'Entry inside 09:15–15:15', 'KEPT', 'entry 10:02 (risk.yaml last_new_entry_time_ist: the spot freezes at 15:15)'),
      check('chase', 'Fill within the chase limit 10%', 'N/A', 'personal trade, no alert linked'),
      slipped ? check('exitStop', 'Exit at or before the stop', 'BROKEN', 'exit 3.70 was 0.30 pts past the stop 4.00: ₹1,500.00 = 0.50 trade R')
        : check('exitStop', 'Exit at or before the stop', 'KEPT', 'stop not reached'),
      check('plan', 'Exit before the plan time 15:15', 'KEPT', 'exit 10:40 (early_exit.yaml)'),
      check('size', 'Size within the lots the cash allowed', 'UNAVAILABLE', 'sizing at entry is not stored with a closed leg')]};
}
export const POSITIONS = {
  as_of: iso(5000), items: [OPEN_A, OPEN_B, closedLeg(0), closedLeg(1, '2026-10-23', -9870)],
  day: {date: '2026-10-23', trades: 2, wins: 1, losses: 1, open_legs: 2, entries_today: 4, realised: -6800, unrealised: -220,
    closed_gross: -6800, costs: 139, closed_net: -6939, charges_breakdown: {brokerage: 80, stt: 36, exchange: 12, gst: 11},
    // T-2113: the Tracker's one day net: -6,800 realised - 220 open - 139 charges paid today
    day_net: {value: -7159, realised: -6800, unrealised: -220, charges: 139, charges_closed: 139, charges_open: 0, legs: 4, open_legs: 2,
      state: 'LIVE', stale: false, as_of: iso(11_000), label: 'live', source: 'Trade Tracker fills (fixture)'},
    // T-993: the trades service's recorded best point of the day net (SIMULATED)
    kept_today: {session: '2026-10-23', state: 'OK', best: 2930.5, best_at: at('10:40:00'), now: -7159, kept_pct: 0, given_back: 10089.5,
      trades_since: 2, basis: 'the day net every screen shows (fixture)', reason: null},
    after_exit: null, gave_back_sessions: {rows: [], basis: 'fixture'}},
  sync: {last_ok_sync_at: iso(11_000), last_sync_status: 'OK', market: 'OPEN'},
};
export const TRADES = {items: [closedLeg(0), closedLeg(1, '2026-10-23', -9870), closedLeg(2, '2026-10-21'), closedLeg(3, '2026-10-20', -400)], totals: null};
export const RISK_DAY_T = {...RISK_DAY, pattern: {facts: {losses_in_a_row: 1, wins: 1, losses: 1}, checks: [{name: 'loss_streak', label: 'Losing trades in a row today', status: 'OK', value: 1, limit: 3, text: '1 losing trade(s) in a row today (your preference warns at 3).'}]},
  account: {live_cash: 87119, live_cash_as_of: iso(360_000), opening_balance: 65454}};
export const KITE_HOLDINGS = [
  {symbol: 'SHIPWAVES', exchange: 'BSE', quantity: 20000, avgPrice: 12, ltp: 3.1, pnl: -178000, dayChangePct: 0},
  {symbol: 'RELIANCE', exchange: 'NSE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
];

/** The shell plus every Trades and Holdings read. `onRequest` sees each backend request (to count reads). */
export async function mockTrades(page: Page, o: {positions?: unknown; trades?: unknown; riskDay?: unknown; holdings?: unknown; session?: Record<string, unknown> | null; alerts?: unknown; onRequest?: (r: Request) => void} = {}) {
  await mockShell(page, {riskDay: o.riskDay === undefined ? RISK_DAY_T : o.riskDay, session: o.session, alerts: o.alerts, onRequest: o.onRequest});
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/trades/personal/positions*', r => r.fulfill(json(o.positions === undefined ? POSITIONS : o.positions)));
  await page.route('**/api/trades/personal/trades*', r => r.fulfill(json(o.trades === undefined ? TRADES : o.trades)));
  await page.route('**/api/trades/personal/prices*', r => r.fulfill(json({items: [], quote: {state: 'LIVE', label: 'live (simulated)'}})));
  await page.route('**/api/trades/analytics*', r => r.fulfill(json({period: 'month', n: 4, metrics: {}})));
  await page.route('**/broker/kite/positions', r => r.fulfill(json({net: [], day: []})));
  await page.route('**/zerodha/holdings/manual', r => r.fulfill(json({rows: [], count: 0, source: 'manual-store', updatedAt: null, rupees: true})));
  await page.route('**/zerodha/holdings?*', r => r.fulfill(json(o.holdings === undefined ? KITE_HOLDINGS : o.holdings)));
  // T-2507 C: History > Journal and evening notes (the server's day lists; a spec routes its own notes after this)
  await page.route('**/session/notes', r => r.fulfill(json({date: '2026-10-23', items: []})));
  await page.route('**/session/screenshots', r => r.fulfill(json({date: '2026-10-23', items: []})));
}
