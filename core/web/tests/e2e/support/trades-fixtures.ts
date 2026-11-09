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
  ltp: 6.87, pnl: 405, unrealised: 405, gross_since_entry: 405, open_pnl: 405, gross_since_entry_basis: 'Kite mark × quantity', realised: 0, pnl_pct: 4.1,
  opened_at: at('11:20:00'),
  levels: {status: 'AVAILABLE', stop: 4.05, targets: [8.7, 10.85, 13.3], underlying_invalidation: 520, method: 'atr', config_version: 'levels-v3'},
  risk_now: {stop: 4.05, stop_source: 'MIA_RULE', risk_at_stop: 3825, risk_at_stop_r: 0.9, r_multiple_now: 0.1},
  broker_gtt: {status: 'AVAILABLE', triggers: [{label: 'STOP_TRIGGER', trigger: 5, price: 4.9, quantity: 1500, covers_position: true}]},
  events: [{type: 'POSITION_OPENED', at: at('11:20:00'), price: 6.6}],
  ...extra,
});
export const OPEN_A = open('O1', 'KALYANKJIL OCT 530 PE');
export const OPEN_B = open('O2', 'AXISBANK NOV 1200 PE', {avg_price: 23.5, ltp: 23.1, pnl: -625, unrealised: -625, gross_since_entry: -625, open_pnl: -625, lot_size: 625, quantity: 625, lots: 1,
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

// Owner 8 Nov 2026 (Trades rebuild): the Trades page's ONE read, the trades service's prepared view
// (core/trades/trades_view.py, view_parts.py, kite_check.py shapes), SIMULATED, consistent with POSITIONS above.
const openRow = (p: ReturnType<typeof open>, word: string, target: number | null, help: string | null) => ({
  id: p.id, name: p.display_name, symbol: p.tradingsymbol, exchange: p.exchange, side: p.side, product: p.product, underlying: p.underlying,
  qty: p.quantity, lots: p.lots, entry: p.avg_price, now: {price: p.ltp, at: iso(4000), word: 'live', help: 'live · Kite stream (simulated)'},
  pnl: p.pnl, pnl_pct: p.pnl_pct ?? null, pnl_help: null, stop: p.risk_now?.stop ?? null, target, plan_exit: null,
  plan: {stop: null, targets: null, exit_at: null, source: null}, opened_at: p.opened_at, carried: false, word, help,
  keep: word === 'hold' ? {word: 'trail', stop: 6.6, locks: 0, help: 'Hold; move the stop to cost to keep the gain (simulated)'} : null,
  alert: {type: 'STOP_NEAR', at: iso(60_000), help: 'Near the stop (simulated)'}, gift: {word: 'against', help: 'Against this bought put (simulated)'}});
const closedRow = (t: ReturnType<typeof closedLeg>) => ({
  id: t.id, rev: `rev-${t.id}`, name: t.display_name, symbol: t.tradingsymbol, side: t.side, product: t.product, underlying: t.underlying,
  qty: t.quantity, entry: t.entry_price, exit: t.exit_price, net: t.net_since_entry,
  pct: Math.round((t.exit_price - t.entry_price) / t.entry_price * 1000) / 10, r: t.r_net, entry_at: t.entry_at, exit_at: t.exit_at,
  day: t.exit_at.slice(0, 10), word: t.net_since_entry > 0 ? 'won' : 'lost', help: null});
export const VIEW = {rev: 'sim-1', built_at: iso(2000), full: true, source: 'PERSONAL', label: 'Your trades (simulated)', parts: {
  open: {state: 'ok', rows: [openRow(OPEN_A, 'hold', 8.7, 'Hold with the stop 4.05 (simulated)'), openRow(OPEN_B, 'no stop', null, 'No stop set')]},
  closed: {state: 'ok', rows: TRADES.items.map(closedRow).sort((a, b) => b.exit_at.localeCompare(a.exit_at))},
  totals: {state: 'ok', today: {label: 'Fri 23 Oct', is_today: true, net: -7159, charges: 139, trades: 2, won: 1, lost: 1, open: -220, word: 'live',
    help: 'live'}, week: {label: 'Week from Mon 19 Oct', from: '2026-10-19', to: '2026-10-23', net: -4409, trades: 4, won: 2, lost: 2, unknown: 0,
    open: -220, word: 'down', help: 'Closed this week, after charges. Open P&L is apart.'}},
  kite: {state: 'match', word: 'match', reason: 'Kite and your record agree at the same live prices, before charges.', kite_total: -7020,
    mm_total: -7020, difference: 0, read_at: iso(11_000), rows: [
      {symbol: OPEN_A.tradingsymbol, name: OPEN_A.display_name, kite_pnl: 405, kite_qty: 1500, kite_avg: 6.6, mm_pnl: 405, difference: 0, legs: [], word: 'match'},
      {symbol: OPEN_B.tradingsymbol, name: OPEN_B.display_name, kite_pnl: -625, kite_qty: 625, kite_avg: 23.5, mm_pnl: -625, difference: 0, legs: [], word: 'match'}]},
  sync: {at: iso(11_000), word: 'ok', market: 'OPEN', help: 'Your trades come from Kite automatically; Sync now reads them at once.'},
  gift: {state: 'ok', price: 25040, gap_pct: 0.2, at: iso(3_600_000), word: 'up', help: 'GIFT NIFTY implies NIFTY opens about +0.2% (simulated).'},
  results: {state: 'ok', row: {trades: 4, win_pct: 50, net: -4409, net_partial: -4409, net_unknown: 0, best: 2930.5, worst: -9870, avg_hold_min: 38},
    by_type: [{kind: 'OWN_CALL', family: null, trades: 4, won: 2, lost: 2, net: -4409}], not_checked: 0,
    losing: [{kind: 'OWN_CALL', family: null, trades: 4, won: 2, lost: 2, net: -4409}], losing_days: 60,
    losing_help: 'Only a type whose net is below zero is listed.', help: 'Your closed trades of the last 30 days (simulated).',
    // T-3284: the Performance figures and the equity and drawdown chart (simulated)
    performance: {figures: {net_pnl: {value: -4409, n: 4, n_missing_costs: 0, partial_value: -4409}, win_rate: {value: 0.5, n: 4},
      expectancy: {value: null, n: 4, reason: 'LOW_SAMPLE', min_n: 20}, expectancy_r: {value: null, n: 0, reason: 'LOW_SAMPLE', min_n: 20},
      profit_factor: {value: null, n: 4, reason: 'LOW_SAMPLE', min_n: 20}, charges: {value: 160, n: 4, drag_pct_of_gross: 1.2}},
    max_drawdown: {value: -9870, n: 4}, streaks: {longest_loss: 1, longest_win: 1, n: 4}, r_unknown: 4,
    equity: [{at: iso(86_400_000 * 3), date: '2026-11-03', equity: 2930.5, drawdown: 0, id: 's1'},
      {at: iso(86_400_000 * 2), date: '2026-11-04', equity: -6939.5, drawdown: -9870, id: 's2'}],
    days: [{date: '2026-11-03', net: 2930.5, cumulative: 2930.5, drawdown: 0, trades: 1}]}}}};
export const EMPTY_VIEW = {...VIEW, rev: 'sim-empty', parts: {...VIEW.parts, open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: []},
  totals: {state: 'ok', today: {...VIEW.parts.totals.today, net: 0, trades: 0, won: 0, lost: 0, open: 0},
    week: {...VIEW.parts.totals.week, net: 0, trades: 0, won: 0, lost: 0}},
  kite: {state: 'not_compared', word: 'not compared', reason: 'Before the open Kite still lists the last session’s closed positions.',
    kite_total: null, mm_total: null, difference: null, rows: []}}};

/** The shell plus every Trades and Holdings read. `onRequest` sees each backend request (to count reads). */
export async function mockTrades(page: Page, o: {positions?: unknown; trades?: unknown; view?: unknown; riskDay?: unknown; holdings?: unknown; session?: Record<string, unknown> | null; alerts?: unknown; onRequest?: (r: Request) => void} = {}) {
  await mockShell(page, {riskDay: o.riskDay === undefined ? RISK_DAY_T : o.riskDay, session: o.session, alerts: o.alerts, onRequest: o.onRequest});
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  // the Charts rail and the quick views still read the positions dataset; the Trades page reads only its view
  await page.route('**/api/trades/personal/positions*', r => r.fulfill(json(o.positions === undefined ? POSITIONS : o.positions)));
  await page.route('**/api/trades/personal/closed*', r => r.fulfill(json(o.trades === undefined ? TRADES : o.trades)));
  await page.route('**/api/trades/personal/view*', r => r.fulfill(json(o.view === undefined ? VIEW : o.view)));
  // one closed trade's file (the trade journal), read when its row is opened
  await page.route('**/api/trades/personal/closed/*', r => {
    const id = decodeURIComponent(new URL(r.request().url()).pathname.split('/').pop() || '');
    const item = TRADES.items.find(t => t.id === id);
    return r.fulfill(item ? json({item: {...item, fills: [], fills_reason: 'fills not kept for this simulated trade'}}) : {status: 404, contentType: 'application/json', body: '{"detail":"closed trade not found"}'});
  });
  await page.route('**/kite/positions', r => r.fulfill(json({net: [], day: []})));
  await page.route('**/zerodha/holdings?*', r => r.fulfill(json(o.holdings === undefined ? KITE_HOLDINGS : o.holdings)));
  // T-2507 C: History > Journal and evening notes (the server's day lists; a spec routes its own notes after this)
  await page.route('**/session/notes', r => r.fulfill(json({date: '2026-10-23', items: []})));
  await page.route('**/session/screenshots', r => r.fulfill(json({date: '2026-10-23', items: []})));
}
