import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { configContext } from './support/config-context.js';
import {
  BACKEND_TICKETS, buildLanes, closedSummary, openCardView, riskWords, stopDistance, target1Today, closedReview, entryStopOf, exitSourceOf, fillsTable, fmtTradeR, levelMeasure, partialExit,
  positionSyncNotice, readPlan, rBuckets, ruleAdherence, rowChip, ruleLevels, shortIstDay, squareOffFact, stopReached, stopReachedText, stripFigures, timeState, tradingMonth,
  marketSession,
} from '../components/personal/model.js';
import fmtCore from '../lib/desk-logic/fmt-core.js';   // T-2376: the one per-lot money rule lives in fmt-core
const {moneyFromEntry} = fmtCore;
import { LEARN_KEY, readLearn, writeLearn } from '../components/personal/teaching.js';
import { TradeHead, levelRow, tradeCards } from '../components/personal/TradeFile.jsx';
// T-1402: the trade's detail is the template's cards now; this renders the head and every card (body, more, drawer) in one
// piece so the content checks below read all of it, as the old seven-step file did.
function TradeFile({ row, ctx }) {
  return <section aria-label="Trade file" data-testid="trade-file"><TradeHead row={row} ctx={ctx} />
    {tradeCards(row, ctx).map(c => <article key={c.id} data-card={c.id}><h3>{c.title}</h3>{c.chip || null}{c.body}{c.full || null}{c.detail || null}</article>)}</section>;
}
import { positionPriceStatus } from '../components/personal/live-prices.js';
import { tradeRisk } from '../lib/open-risk.js';
import { istEventTime } from '../lib/ist-format.js';
import { chaseLine, closedSentence, keyCards, openSentence, priceLadder, riskSentence, ruleTally, termsFor, underlyingLine } from '../components/personal/plain.js';
import Performance, { TradingCalendar } from '../components/personal/Performance.jsx';
import AfterMount from '../components/ui/AfterMount.jsx';
import { PersonalTradesView, tickFlash, todaySections } from '../components/personal/PersonalTrades.jsx';
import { ruleCounts, tradesKpis } from '../components/personal/trades-kpis.jsx';
import DESK_FMT from '../lib/desk-logic/desk-format.js';
import { readDataset } from '../hooks/query-core';

// T-391 Personal trades. Config is the Orchestrator's config/context answer over MIA's REAL files (market_calendar.json,
// early_exit.yaml, broker_rules.yaml, risk.yaml; T-1208). Every Tracker and risk-day body below is SIMULATED (the trader review's DEMO trades, in the API shape).
const here = path.dirname(fileURLToPath(import.meta.url));
const config = configContext();
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const D = '2026-10-08';   // Thursday, a trading day
const ist = (hms, day = D) => Date.parse(`${day}T${hms}+05:30`);
const at = (hms, day = D) => new Date(ist(hms, day)).toISOString();
const NOW = ist('11:45:00');
const ctxFor = (extra = {}) => ({ config, now: NOW, phone: false, day: { entries_today: 5 }, learn: false, strip: {}, ...extra });
// T-2513: an open leg as the Tracker serves it: its one level block (level_sources.mia, trade_tracker personal_rules
// level_sources) built from its rule levels. Trades reads the targets there (lib/position-levels.js positionLevels).
const served = p => ({ ...p, level_sources: { ...(p.level_sources || {}), mia: { source: 'MIA_RULE', status: p.levels?.status ?? null,
  stop: p.levels?.status === 'AVAILABLE' ? p.levels.current_stop ?? p.levels.stop : null,
  targets: p.levels?.status === 'AVAILABLE' ? p.levels.targets || [] : [] } } });

// C1: NIFTY 25050 PE, closed today, MIA rule stop at entry, kept every rule (review must-fix 1 figures).
const C1 = {
  id: 'C1', status: 'CLOSED', tradingsymbol: 'NIFTY26O1325050PE', display_name: 'NIFTY 13th w OCT 25050 PE', underlying: 'NIFTY', option_type: 'PE', kind: 'OPTION',
  exchange: 'NFO', product: 'MIS', side: 'BUY', entry_at: at('10:02:00'), exit_at: at('10:40:00'), entry_price: 80.75, exit_price: 98.30,
  quantity: 65, lots: 1, lot_size: 65, gross_pnl: 1140.75, net_pnl: 1078.91, gross_since_entry: 1140.75, gross_since_entry_basis: 'FIFO fills', charges_since_entry: 61.84, charges_since_entry_basis: 'broker charges incl. square-off', net_since_entry: 1078.91, net_since_entry_basis: 'gross − charges', pnl_today: 1140.75, pnl_today_basis: 'FIFO fills', charges_today: 61.84, charges_today_basis: 'broker charges incl. square-off', net_today: 1078.91, net_today_basis: 'gross − charges', r_gross: 2.01, r_net: 1.90, r_multiple: 2.01,
  r_basis: "R-multiple of the trade's own risk |entry - stop recorded at entry| (not 1R)",
  costs: { brokerage: 40, stt: 9.58, exchange: 4.14, sebi: 0.01, stamp_duty: 0.16, gst: 7.95, total: 61.84, orders: 2 },
  stop: 72.00, stop_source: 'MIA_RULE', outcome: 'T1_BEFORE_STOP', exit_slip: null, user_stop_moves: [], events: ['TARGET_1_HIT'], hold_minutes: 38,
  levels_at_entry: { stop: 72.00, targets: [98.25, 115.75], method: 'atr', config_version: 'levels-v3' },
  // T-1525: the Tracker's rule review of the leg (trade_tracker/personal_trades.py closed_rule_review), rendered as sent
  review: { verdict: 'PARTLY_CHECKED', broken: [], learn: 'Nothing broken.', checks: [
    { id: 'stop', label: 'Stop recorded at entry', status: 'KEPT', detail: 'rule stop 72.00' },
    { id: 'window', label: 'Entry inside 09:15–15:15', status: 'KEPT', detail: 'entry 10:02 (risk.yaml last_new_entry_time_ist: the spot freezes at 15:15)' },
    { id: 'chase', label: 'Fill within the chase limit 10%', status: 'N/A', detail: 'personal trade, no alert linked' },
    { id: 'exitStop', label: 'Exit at or before the stop', status: 'KEPT', detail: 'stop not reached' },
    { id: 'plan', label: 'Exit before the plan time 15:15', status: 'KEPT', detail: 'exit 10:40 (early_exit.yaml)' },
    { id: 'size', label: 'Size within the lots the cash allowed', status: 'UNAVAILABLE', detail: 'sizing at entry is not stored with a closed leg' }] },
};
// C2: NIFTY 25150 CE, chased, stop reached, exit 4.80 past the stop, after... (review must-fix 6/7).
const C2 = {
  ...C1, id: 'C2', tradingsymbol: 'NIFTY26O1325150CE', display_name: 'NIFTY 13th w OCT 25150 CE', option_type: 'CE',
  entry_at: at('09:44:00'), exit_at: at('09:52:00'), entry_price: 92.60, exit_price: 71.80, gross_pnl: -1352, net_pnl: -1410.87, gross_since_entry: -1352, charges_since_entry: 58.87, charges_since_entry_basis: 'broker charges incl. square-off', net_since_entry: -1410.87, net_since_entry_basis: 'gross − charges', pnl_today: -1352, charges_today: 58.87, net_today: -1410.87, r_gross: -1.30, r_net: -1.36,
  costs: { brokerage: 40, stt: 7.00, exchange: 3.80, sebi: 0.01, stamp_duty: 0.18, gst: 7.88, total: 58.87, orders: 2 }, stop: 76.60, outcome: 'STOP_FIRST',
  exit_slip: { points: 4.80, rupees: 312, stop: 76.60, of_trade_risk: 0.30, r: 0.052, text: 'Exit 71.8 was 4.80 beyond the stop 76.6: ₹312.00 slip (0.30 of the trade\'s risk)' },
  events: ['STOP_HIT'],
  review: { verdict: 'RULES_BROKEN', broken: ['exitStop'], learn: 'Exit past the stop cost ₹312.00 (0.30 trade R): exit with a limit order when the stop is reached.', checks: [
    { id: 'stop', label: 'Stop recorded at entry', status: 'KEPT', detail: 'rule stop 76.60' },
    { id: 'window', label: 'Entry inside 09:15–15:15', status: 'KEPT', detail: 'entry 09:44 (risk.yaml last_new_entry_time_ist: the spot freezes at 15:15)' },
    { id: 'chase', label: 'Fill within the chase limit 10%', status: 'N/A', detail: 'personal trade, no alert linked' },
    { id: 'exitStop', label: 'Exit at or before the stop', status: 'BROKEN', detail: 'exit 71.80 was 4.80 pts past the stop 76.60: ₹312.00 = 0.30 trade R' },
    { id: 'plan', label: 'Exit before the plan time 15:15', status: 'KEPT', detail: 'exit 09:52 (early_exit.yaml)' },
    { id: 'size', label: 'Size within the lots the cash allowed', status: 'UNAVAILABLE', detail: 'sizing at entry is not stored with a closed leg' }] },
};
// T2: open, your own stop first 108.00 at 11:13, moved to 104.00 at 11:30 (USER_STOP_MOVED); MIA levels unavailable.
const T2 = served({
  id: 'T2', status: 'OPEN', tradingsymbol: 'NIFTY26O1325200CE', display_name: 'NIFTY 13th w OCT 25200 CE', underlying: 'NIFTY', option_type: 'CE',
  kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lots: 1, lot_size: 65, max_quantity: 65, avg_price: 118.20, anchor_entry: 118.20,
  ltp: 131.60, pnl: 871, unrealised: 871, open_pnl: 871, gross_since_entry: 871, gross_since_entry_basis: 'Kite mark × quantity', gross_since_entry_reason: null, charges_since_entry: null, charges_since_entry_reason: 'final charges are known after exit', net_since_entry: null, net_since_entry_reason: 'final charges are known after exit', pnl_today: 871, pnl_today_basis: 'Kite mark × quantity', charges_today: null, charges_today_reason: 'final charges are known after exit', net_today: null, net_today_reason: 'final charges are known after exit', realised: 0, pnl_pct: 11.34, opened_at: at('11:05:00'),
  levels: { status: 'UNAVAILABLE', stop: null, targets: [], reasons: ['Orchestrator levels unreachable (ConnectError)'] },
  user_plan: { stop: 104.00, initial_stop: 108.00, initial_set_at: at('11:13:00'), set_at: at('11:30:00'), source: 'USER', moves: [{ from: 108.00, to: 104.00, at: at('11:30:00') }] },
  risk_inputs: { status: 'OPEN', entry_charges: 20.5, partial_exit_charges: 0, current_stop: 104.00, stop_source: 'USER' },
  risk_now: { stop: 104.00, stop_source: 'USER', risk_at_stop: 980.4, risk_at_stop_r: 0.16, exit_charges: 30.1, exit_slippage: 6.76, entry_charges: 20.5, r_multiple_now: 1.31 },
  sizing: { budget: null, budget_label: null, risk_at_stop: 663, one_lot_risk: 663, lots_that_fit: null, reason: 'no personal 1R (T-882): facts only' },
  time_facts: { plan_exit_at: '2026-10-08T15:15+05:30', minutes_before: 20, mis_applies: false, mis_note: 'NRML: not auto squared off by Zerodha; an open position carries overnight (D-001)', mis_square_off_at: '15:26', fo_close_at: '15:40', expires_today: false },
  events: [{ type: 'USER_STOP_MOVED', at: at('11:30:00'), price: 104, message: 'your stop moved from 108 to 104 (R stays measured from the stop recorded first, 108)' }],
});
// T3: open, no stop at all (NO STOP).
const T3 = {
  ...T2, id: 'T3', tradingsymbol: 'NIFTY26O1325100PE', display_name: 'NIFTY 13th w OCT 25100 PE', option_type: 'PE', product: 'MIS', avg_price: 71.35, anchor_entry: 71.35, ltp: 74.10,
  pnl: 178.75, unrealised: 178.75, open_pnl: 178.75, gross_since_entry: 178.75, pnl_today: 178.75, user_plan: null, events: [],
  risk_inputs: { status: 'OPEN', entry_charges: 20.1, partial_exit_charges: 0, current_stop: null, stop_source: null },
  risk_now: { stop: null, stop_source: null, risk_at_stop: null, risk_at_stop_r: null, r_multiple_now: null, text: 'UNKNOWN: no stop set' },
  time_facts: { ...T2.time_facts, mis_applies: true, mis_note: null },
};
// E1: partial exit (BANKNIFTY, lot 30): bought 60 @ 210.00, sold 30 @ 224.00, 30 still open.
const E1 = served({
  ...T2, id: 'E1', tradingsymbol: 'BANKNIFTY26OCT56500PE', display_name: 'BANKNIFTY OCT 56500 PE', underlying: 'BANKNIFTY', lot_size: 30, quantity: 30, lots: 1,
  max_quantity: 60, avg_price: 210, anchor_entry: 210, ltp: 205, realised: 420, unrealised: -150, pnl: -150, open_pnl: -150, booked_today: 420, gross_since_entry: 270, gross_since_entry_basis: 'realised + open gross', charges_since_entry: null, charges_since_entry_reason: 'final charges are known after exit', net_since_entry: null, net_since_entry_reason: 'final charges are known after exit', pnl_today: -150, charges_today: null, charges_today_reason: 'final charges are known after exit', net_today: null, net_today_reason: 'final charges are known after exit', user_plan: null, events: [],
  levels: { status: 'AVAILABLE', stop: 196, targets: [238, 252] }, risk_now: { stop: 196, stop_source: 'MIA_RULE', risk_at_stop: 512, risk_at_stop_r: 0.09, r_multiple_now: -0.36 },
  risk_inputs: { status: 'OPEN', entry_charges: 40.2, partial_exit_charges: 39.95, current_stop: 196, stop_source: 'MIA_RULE' },
});
// risk-day (T-882 facts-only shape: no 1R or daily budget): UNAVAILABLE because T3 has no stop; the leg with a stop is known.
const RISK_DAY_NO_STOP = {
  enforcement: 'ADVISORY', blocking: false, one_r: null, one_r_available: null, daily_budget: null, remaining: null, realised_net: null, open_risk: null, used: null, used_pct: null,
  legs: [{ name: 'NIFTY 13th w OCT 25200 CE', pnl_at_stop: -1695.0, reason: null }, { name: 'NIFTY 13th w OCT 25100 PE', pnl_at_stop: null, reason: 'no stop set on NIFTY 13th w OCT 25100 PE' }],
  unavailable: { used: 'no stop set on NIFTY 13th w OCT 25100 PE', daily_budget: 'removed (T-882): no personal rule' },
};
const RISK_DAY_OK = { ...RISK_DAY_NO_STOP, realised_net: -331.96, open_risk: 1794, used: 2125.96, used_pct: null, unavailable: { daily_budget: 'removed (T-882): no personal rule' },
  legs: [{ name: 'A', pnl_at_stop: -1794 }] };
const DAY = { realised: -211.25, closed_gross: -211.25, costs: 120.71, unrealised: 356.75, open_legs: 3, entries_today: 5, minutes_since_last_loss: 113,
  // T-2113: the Tracker's one day net (closed + open at the latest price - charges paid today)
  day_net: { value: -331.96, realised: -211.25, unrealised: 356.75, charges: 477.46, charges_closed: 120.71, charges_open: 356.75, legs: 5, open_legs: 3,
    state: 'LIVE', stale: false, as_of: '2026-10-28T09:30:00+00:00', label: 'live', source: 'Trade Tracker fills' } };

describe('config is read from MIA, not hard-coded', () => {
  it('plan exit, reminder, MIS square-off, entry window and the NSE holiday calendar', () => {
    expect(config.facts.planExit).toBe('15:15');
    expect(config.facts.planExitReminderMin).toBe(20);
    expect(config.facts.misFo).toBe('15:26');
    expect(config.facts.marketOpen).toBe('09:15');
    expect('openingMinutes' in config.rules).toBe(false);   // T-874 / T-2122: the opening window is deleted
    expect(config.facts.lastEntry).toBe('15:15');     // T-874: INDEX.close resolved (the spot freezes then)
    expect(config.facts.banExempt).toContain('NIFTY');
    expect(config.calendar.holidays).toContain('2026-10-02');
  });
});

describe('trade R is the only R; there is no account R unit (T-885)', () => {
  it('formats trade R with its label; a bare R never appears', () => {
    expect(fmtTradeR(1.9)).toBe('+1.90 trade R');
    expect(fmtTradeR(-1.36)).toBe('−1.36 trade R');
    expect(fmtTradeR(null)).toBe('trade R not known');
  });
  it('T-913: a closed trade labels the events the Tracker marks retired (alerts.yaml retired.events), no client list', () => {
    // the old client list had LIMIT_STOP_ADVISED / LIMIT_LOSS_EXIT only, so a stored DAILY_LIMIT_REACHED read as live
    const p = { ...C1, events: ['DAILY_LIMIT_REACHED', 'LIMIT_STOP_ADVISED', 'TARGET_1_HIT'], retired_events: ['DAILY_LIMIT_REACHED'] };
    const html = text(renderToStaticMarkup(<TradeFile row={{ id: 'C1', kind: 'closed', p }} ctx={ctxFor()} />));
    expect(html).toContain('Daily limit reached (retired rule)');
    expect(html).toContain('Target 1 hit');
    expect(html).not.toContain('Target 1 hit (retired rule)');
    expect(html).not.toContain('Limit stop advised (retired rule)');   // the server did not list it: no client guess
  });
  it('a closed trade file shows net trade R from the Tracker and rupees, never R (acct) or 1R', () => {
    const html = text(renderToStaticMarkup(<TradeFile row={{ id: 'C1', kind: 'closed', p: C1 }} ctx={ctxFor()} />));
    expect(html).toMatch(/\+2\.01 trade R \/ \+1\.90 trade R/);
    expect(html).toMatch(/Net today \+₹1,078\.91/);
    expect(html).not.toMatch(/R \(acct\)|\b1R\b|account R/);
    expect(html).not.toMatch(/\d R net\b/);
    expect(html).not.toMatch(/[+−-]?\d+\.\d{2}R\b/);   // the old "+1.90R" form
  });
  it('an earlier day: trade R still shows and no per-day 1R gap is listed', () => {
    const old = { ...C1, entry_at: at('10:02:00', '2026-10-06'), exit_at: at('10:40:00', '2026-10-06') };
    const html = text(renderToStaticMarkup(<TradeFile row={{ id: 'C1', kind: 'closed', p: old }} ctx={ctxFor()} />));
    expect(html).not.toMatch(/1R of that day|R \(acct\)/);
    expect(html).toMatch(/\+1\.90 trade R/);
  });
});

describe('T-1529: one money-from-entry function for the levels and the price ladder', () => {
  it('is side-signed, per lot or per quantity, and unknown (null) without the level, the entry or the size', () => {
    expect(moneyFromEntry(196, 210, 30)).toBe(-420);            // a long's stop 14 pts under the entry, 1 lot of 30
    expect(moneyFromEntry(196, 210, 30, -1)).toBe(420);         // the mirror for a sell
    expect([moneyFromEntry(null, 210, 30), moneyFromEntry(196, null, 30), moneyFromEntry(196, 210, null)]).toEqual([null, null, null]);
  });
  it('the price ladder per lot and the Trades level per lot are the same number', () => {
    const leg = served({ id: 'L', side: 'BUY', quantity: 60, lot_size: 30, avg_price: 210, anchor_entry: 210, ltp: 220, status: 'OPEN',
      levels: { status: 'AVAILABLE', stop: 196, targets: [230], current_stop: 196 } });
    const t1 = priceLadder(leg, { open: true }).find(r => r.key === 't1');
    expect(t1.perLotN).toBe(levelMeasure(230, leg).perLot);
    expect(t1.perLotN).toBe(600);
    expect(t1.rupeesN).toBe(moneyFromEntry(230, 210, 60));
  });
});

describe('trade R is measured from the stop recorded at entry, also after a stop move', () => {
  it('open leg: your first stop 108 is the denominator; the move to 104 is a fact', () => {
    expect(entryStopOf(T2)).toMatchObject({ stop: 108, source: 'USER' });
    // a level 10.20 pts above the entry is +1.00 trade R against the entry stop (it would be 0.71 against the moved stop)
    expect(levelMeasure(128.4, T2).tradeR).toBeCloseTo(1.0, 6);
    const html = text(renderToStaticMarkup(<TradeFile row={{ id: 'T2', kind: 'open', p: T2 }} ctx={ctxFor()} />));
    expect(html).toMatch(/Stop recorded at entry \(trade R uses this\) 108\.00 · your stop · 11:13/);
    expect(html).toMatch(/Current stop 104\.00 · your stop/);
    expect(html).toMatch(/Stop moved 108\.00 → 104\.00 at 11:30 \(you\); trade R stays measured from the stop recorded at entry/);
    expect(html).toMatch(/Now \+1\.31 trade R/);
  });
  it('the MIA rule stop at entry is preferred over yours; a closed leg uses the Tracker\'s stop', () => {
    expect(entryStopOf({ ...T2, levels: { status: 'AVAILABLE', stop: 110, targets: [] } })).toMatchObject({ stop: 110, source: 'MIA_RULE' });
    expect(entryStopOf({ ...C1, stop: 108, stop_source: 'USER_AT_ENTRY', user_plan: { initial_set_at: at('10:05:00') } })).toMatchObject({ stop: 108, source: 'USER' });
  });
  it('MIA rule levels are kept for an unlinked trade, or UNAVAILABLE with the reason', () => {
    expect(ruleLevels(T2)).toMatchObject({ available: false, reason: 'Orchestrator levels unreachable (ConnectError)' });
    const lv = ruleLevels(E1);
    expect(lv.available).toBe(true);
    expect(lv.rows[0]).toMatchObject({ key: 'stop', value: 196, pts: -14, perLot: -420, tradeR: -1 });
    expect(lv.rows[1].tradeR).toBeCloseTo(2, 6);
  });
});

describe('partial exits', () => {
  it('held 1 of 2 lots · realised net (gross − partial-exit charges from the Tracker) · open gross', () => {
    const pe = partialExit(E1);
    expect(pe).toMatchObject({ held: 1, most: 2, realisedGross: 420, charges: 39.95, openGross: -150 });
    expect(pe.realisedNet).toBeCloseTo(380.05, 6);
    expect(pe.text).toBe('held 1 of 2 lots · realised +₹380.05 net · open −₹150.00 gross');
    expect(partialExit(T2)).toBeNull();
  });
  it('unknown partial-exit charges never give a net', () => {
    const pe = partialExit({ ...E1, risk_inputs: { partial_exit_charges: null } });
    expect(pe.realisedNet).toBeNull();
    expect(pe.text).toMatch(/realised \+₹420\.00 gross \(exit charges not known\)/);
  });
  it('the strip realised figure is since entry minus charges paid today (T-2260), including partial exits', () => {
    const s = stripFigures({ day: DAY, positions: [C1, C2], riskDay: RISK_DAY_OK, phone: false, now: NOW });
    expect(s.realised).toMatchObject({ value: -331.96, sub: 'since entry (your average price) − charges paid today' });
  });
  it('T-1012: an empty today summary shows the no-trades reason once across realised, gross and charges', () => {
    const strip = stripFigures({day: DAY, positions: [], riskDay: null, sync: {}, phone: false, now: NOW});
    const lanes = buildLanes({positions: {items: []}, trades: {items: []}, now: NOW});
    expect(strip.realised.value).toBeNull();
    expect(strip.gross.value).toBeNull();
    expect(strip.charges.value).toBeNull();
    expect(strip.realised.sub).toBe('No trades closed today');
    // T-2113 (29 Oct, lead): a day the Tracker answered with no trades is its day net ₹0, said "no trades today" (never
    // "not available"); gross and charges sit in its drawer
    const kpis = tradesKpis({day: {...DAY, trades: 0, day_net: {...DAY.day_net, value: 0, legs: 0}}, strip, lanes, ctx: ctxFor({strip})});
    expect(kpis[0]).toMatchObject({id: 'net', value: '₹0', change: 'no trades today'});
    const html = renderToStaticMarkup(<PersonalTradesView kpis={kpis} lanes={lanes} range={{from: '2026-09-08', to: D}} selectedId={null}
      viewed={new Set()} errors={{}} strip={strip} ctx={ctxFor({strip})} />);
    expect(text(html).match(/No trades closed today/g) || []).toHaveLength(1);   // the Closed today section, once
  });
  it('T-1478: Net today is signed (+₹1,924 / −₹1,924), never unsigned', () => {
    const lanes = buildLanes({positions: {items: []}, trades: {items: []}, now: NOW});
    const strip = {...stripFigures({day: DAY, positions: [], riskDay: null, now: NOW})};
    for (const v of [1924, -1924]) {
      const net = tradesKpis({day: {...DAY, trades: 2, day_net: {...DAY.day_net, value: v}}, strip, lanes, ctx: ctxFor({strip})}).find(k => k.id === 'net');
      expect(net.value).toBe(v > 0 ? '+₹1,924' : '−₹1,924');
    }
  });
});

// Owner 5 Nov 2026 02:00-02:08 (live /personal-trades: four cramped lines per card, "Risk not known", truncated
// sentences; "Needs you, open and carried... all are same"): ONE Open list, act-now first then by the money at risk; each
// card is glance-and-pick (name + one urgency chip, P&L, Now, the stop line, the expected open when valued, chips only for
// a near expiry, an MIS square-off or a carried leg). Old code: Needs you / Open / Carried groups and a levels line.
describe('owner 5 Nov: the open card and the one Open list', () => {
  const cfgOn = (facts) => ({...config, facts: {...config.facts, ...facts}});
  it('an MIS option expiring today: one urgency chip, the money at risk, the square-off chip; no level grid', () => {
    const p = {...T2, product: 'MIS', kind: 'OPTION', expiry: D, risk_now: {stop: 100, stop_source: 'MIA_RULE', risk_at_stop: 1695}};
    const c = openCardView(p, {now: NOW, config: cfgOn({misFo: '15:20'})}, {word: 'EXPIRES TODAY', tier: 'action', why: 'expires'});
    expect(c.urgent).toMatchObject({word: 'Expires today', tier: 'action'});
    expect(c.risk).toMatchObject({text: '₹1,695 at risk'});
    expect(c.chips.map(x => x.text)).toEqual(['Square-off 15:20']);     // the urgency chip already says it expires today
    expect(c.now.text).toBe('₹131.60');
    const html = renderToStaticMarkup(<PersonalTradesView lanes={buildLanes({positions: {items: [p]}, trades: {items: []}, now: NOW})} range={{from: D, to: D}} viewed={new Set()} errors={{}}
      strip={{}} ctx={ctxFor({config: cfgOn({misFo: '15:20'})})} />);
    expect(text(html)).toMatch(/₹1,695 at risk/);
    expect(text(html)).toMatch(/Square-off 15:20/);
    expect(html).not.toMatch(/data-testid="row-levels"|Avg 118\.20/);
  });
  it('owner 5 Nov: a leg whose fills were never stored shows its estimated P&L on the card, labelled, and in Open P&L', () => {
    // the trades service's estimate (fills not stored): gross = (621.75 − 519.60) × 65, net if closed now after charges
    const p = {...T2, ltp: 621.75, avg_price: 519.6, quantity: 65, pnl: null, unrealised: null, fill_count: null,
      open_pnl: 6639.75, gross_since_entry: 6639.75, gross_since_entry_reason: null,
      gross_since_entry_basis: 'ESTIMATE_AVERAGE_ENTRY_NO_FILLS: open quantity x (price - average entry (fills not stored)); before charges',
      net_since_entry: null, net_since_entry_estimate: 6580.12};
    const c = openCardView(p, {now: NOW, config}, {word: 'OPEN', tier: 'info'});
    expect(c.pnl).toMatchObject({text: 'estimate'});
    expect(c.pnl.title).toMatch(/average entry \(fills not stored.*₹6,580/);
    const lanes = buildLanes({positions: {items: [p]}, trades: {items: []}, now: NOW});
    const html = renderToStaticMarkup(<PersonalTradesView lanes={lanes} range={{from: D, to: D}} viewed={new Set()} errors={{}}
      strip={{}} ctx={ctxFor()} />);
    expect(text(html)).toMatch(/\+₹6,639\.75|\+₹6,640/);
    expect(html).toMatch(/data-testid="card-pnl-estimate"/);
    const strip = stripFigures({positions: [p], trades: [], day: {}, now: NOW});
    expect(strip.open.value).toBe(6639.75);
    expect(strip.open.sub).toMatch(/1 estimated from the average entry/);
    // a fills-basis figure carries no estimate label
    expect(openCardView(T2, {now: NOW, config}, {word: 'OPEN', tier: 'info'}).pnl).toBeNull();
  });
  it('a stock (CNC) without a stop: "No stop" in act tone, no money, no chips, never ₹0', () => {
    const c = openCardView({...T2, product: 'CNC', kind: 'EQUITY', expiry: null, levels: {status: 'AVAILABLE', stop: null, targets: []}, user_plan: null, risk_now: {stop: null}}, {now: NOW, config});
    expect(c.stop).toMatchObject({text: 'No stop', tone: 'act'});
    expect(c.risk).toBeNull();
    expect(c.chips).toEqual([]);
  });
  it('the stop line: the distance in percent, "passed" in crit tone past the stop, act when the Tracker said near', () => {
    const at = {...T3, levels: {status: 'AVAILABLE', stop: 70, targets: []}, risk_now: {stop: 70, stop_source: 'MIA_RULE', risk_at_stop: 300}};
    expect(stopDistance(at)).toMatchObject({text: 'Stop 70.00 · 5.5% away', tone: undefined});
    expect(stopDistance({...at, events: [{type: 'STOP_NEAR', at: at.opened_at}]}).tone).toBe('act');
    expect(stopDistance({...at, ltp: 69})).toMatchObject({text: 'Stop 70.00 · passed', tone: 'crit'});
    expect(riskWords(tradeRisk({...at, risk_now: {...at.risk_now, risk_at_stop: -900}}))).toMatchObject({text: 'keeps ₹900'});
  });
  it('one Open list: act-now first (no stop), then by the money at risk; no Needs you or Carried group', () => {
    const small = {...T3, id: 'S', risk_now: {...T3.risk_now, stop: 1, risk_at_stop: 500}};
    const big = {...T3, id: 'B', risk_now: {...T3.risk_now, stop: 1, risk_at_stop: 4200}};
    const bare = {...T3, id: 'N', risk_now: {stop: null}};
    const lanes = buildLanes({positions: {items: [small, big, bare]}, trades: {items: []}, now: NOW});
    expect(Object.keys(lanes).sort()).toEqual(['closedToday', 'earlier', 'open']);
    expect(todaySections(lanes, ctxFor()).open.map(r => r.id)).toEqual(['N', 'B', 'S']);
    expect(todaySections(lanes, ctxFor(), {sortByRisk: true}).open.map(r => r.id)).toEqual(['N', 'B', 'S']);
    const html = renderToStaticMarkup(<PersonalTradesView lanes={lanes} sortByRisk range={{from: D, to: D}} viewed={new Set()} errors={{}} strip={{}} ctx={ctxFor()} />);
    expect(html).not.toMatch(/data-testid="lane-needs"|data-testid="lane-carried"/);
    expect(text(html)).toMatch(/Open · most at risk first/);
  });
  it('a leg past its stop comes before a calm one; a carried leg is a chip on its card, not a group', () => {
    const calm = {...E1, id: 'CALM', carried: true, opened_at: '2026-10-07T05:00:00Z', risk_now: {...E1.risk_now, risk_at_stop: 9000}};
    const hit = {...E1, id: 'HIT', ltp: 190, events: [{type: 'STOP_HIT', at: at('11:40:00'), price: 190}], risk_now: {...E1.risk_now, risk_at_stop: 100}};
    const lanes = buildLanes({positions: {items: [calm, hit]}, trades: {items: []}, now: NOW});
    expect(todaySections(lanes, ctxFor()).open.map(r => r.id)).toEqual(['HIT', 'CALM']);
    const html = renderToStaticMarkup(<PersonalTradesView lanes={lanes} range={{from: D, to: D}} viewed={new Set()} errors={{}} strip={{}} ctx={ctxFor()} />);
    expect(html).not.toMatch(/data-testid="lane-carried"/);
    expect((html.match(/data-testid="card-chip-carried"/g) || []).length).toBe(1);
    expect(html.indexOf('HIT') === -1 || html.indexOf('data-testid="card-urgent"') < html.indexOf('card-chip-carried')).toBe(true);
  });
  it('the expected open shows on the card only when valued, in few words with the inputs in the tooltip', () => {
    const valued = {...E1, at_open: {rupees: 4200.4, range_rupees: [2100, 6300], label: 'RESEARCH · APPROXIMATE', basis: 'delta + gamma (modelled)',
      inputs: {spot_source: 'BANKNIFTY last-session close 2026-11-04 (market-data)', iv: 0.141, iv_source: 'IV from last option price'},
      assumption: "NIFTY's gap applied at an assumed beta of 1 (no beta is measured)"}};
    const c = openCardView(valued, {now: NOW, config});
    expect(c.atOpen).toMatchObject({valued: true, text: 'At open ≈ +₹4,200', tone: 'up'});
    expect(c.atOpen.title).toContain("IV 14.1% (from the option's last price)");
    expect(c.atOpen.title).toContain('Assumes BANKNIFTY moves like NIFTY');
    const html = renderToStaticMarkup(<PersonalTradesView lanes={buildLanes({positions: {items: [valued, {...T3, at_open: {unavailable: 'underlying price, strike or expiry unknown', label: 'RESEARCH'}}]}, trades: {items: []}, now: NOW})}
      range={{from: D, to: D}} viewed={new Set()} errors={{}} strip={{}} ctx={ctxFor()} />);
    expect((html.match(/data-testid="card-at-open"/g) || []).length).toBe(1);
    expect(text(html)).not.toMatch(/not estimated|underlying price, strike or e/);
  });
});

describe('stops, time and the closed-trade review', () => {
  it('shows a carried trade event date in IST and keeps today time-only', () => {
    const now = ist('10:00:00');
    const p = {...C1, events: [
      {type: 'POSITION_OPENED', at: at('06:20:00', '2026-10-07')},
      {type: 'STOP_HIT', at: at('06:25:00', D)},
    ]};
    const html = text(renderToStaticMarkup(<TradeFile row={{id: 'C1', kind: 'closed', p}} ctx={ctxFor({now})} />));
    expect(istEventTime(p.events[0].at, now)).toBe('7 Oct 06:20');
    expect(istEventTime(p.events[1].at, now)).toBe('06:25');
    expect(html).toContain('Events');
    expect(html).toContain('7 Oct 06:20 Position opened');
    expect(html).toContain('06:25 Stop hit');
    expect(html).not.toContain('8 Oct 06:25');
  });

  it('stop reached: points, ₹, trade R, since, qty to exit and the limit-order note', () => {
    const p = { ...T2, ltp: 102.4, quantity: 30, risk_now: { ...T2.risk_now, stop: 104, r_multiple_now: -1.07 },
      events: [{ type: 'STOP_HIT', at: at('11:41:00'), price: 103.9 }] };
    expect(stopReachedText(stopReached(p))).toBe('past the stop 1.60 pts · ₹48.00 · −1.07 trade R · since 11:41 · qty to exit 30 · exit is a limit order (no SL-M on options)');
    expect(rowChip({ kind: 'open', p }, ctxFor()).word).toBe('STOP REACHED');
  });
  // T-2219 (live 29 Oct, NIFTY NOV 22700 CE): a STOP_HIT from an earlier session with the price back above the stop in
  // force is NOT reached now (the Desk said HOLD); the old rule counted any past hit forever. SIMULATED, fixed clock.
  it('stop reached is the current state: an old hit the price recovered from is not reached', () => {
    const now = Date.parse('2026-10-29T05:15:00Z');   // 29 Oct 10:45 IST
    const sources = { in_force: { stop: 400.65, source: 'MIA_RULE', label: 'the rule stop' } };
    const p = { ...T2, user_plan: null, ltp: 506.9, avg_price: 472.8, anchor_entry: 472.8, level_sources: sources,
      risk_now: { ...T2.risk_now, stop: 400.65, stop_source: 'MIA_RULE', r_multiple_now: 0.47 },
      events: [{ type: 'PERSONAL_OPENED', at: '2026-10-27T09:24:25Z', price: 472.8 }, { type: 'STOP_HIT', at: '2026-10-28T03:45:00Z', price: 376 }] };
    expect(stopReached(p, now)).toBeNull();
    expect(rowChip({ kind: 'open', p }, ctxFor({ now })).word).not.toBe('STOP REACHED');
    // the price back through the stop: reached again (the time shown is that last hit)
    expect(stopReached({ ...p, ltp: 398 }, now)).toMatchObject({ since: '2026-10-28T03:45:00Z' });
    // a stop change after the hit supersedes it: no "since" from before the move
    const moved = { ...p, ltp: 398, events: [...p.events, { type: 'TRAIL_MOVED', at: '2026-10-28T05:00:00Z', price: 400.65 }] };
    expect(stopReached(moved, now)).toMatchObject({ since: null });
    expect(stopReached(moved, now).pts).toBeCloseTo(2.65, 6);
    // no price: only a hit from the current session counts (the Desk's earlier-day rule)
    expect(stopReached({ ...p, ltp: null }, now)).toBeNull();
    expect(stopReached({ ...p, ltp: null, events: [{ type: 'STOP_HIT', at: '2026-10-29T04:00:00Z', price: 399 }] }, now)).toMatchObject({ pts: null });
    // a short is reached at or ABOVE its stop, never below it
    const short = { ...p, side: 'SELL', quantity: -65, ltp: 380, events: [], level_sources: { in_force: { stop: 400.65, source: 'MIA_RULE' } } };
    expect(stopReached(short, now)).toBeNull();
    expect(stopReached({ ...short, ltp: 402 }, now).pts).toBeCloseTo(1.35, 6);
  });
  // T-2225 (live 29 Oct, NIFTY NOV 22500 CE): "Stop in force 529.80 · −19.10 pts" was read as measured from the
  // verdict's 548.90; it is points from the first entry 548.90, now said on the row. SIMULATED.
  it('a rule level row names what its points are measured from (the entry)', () => {
    const p = { ...T2, user_plan: null, anchor_entry: 548.9, avg_price: 504.95, quantity: 130, lots: 2, lot_size: 65, ltp: 644.55,
      levels: { status: 'AVAILABLE', stop: 471.9, targets: [601.3, 648.25, 697.0] },
      level_sources: { in_force: { stop: 529.8, source: 'MIA_RULE', label: 'the rule stop' } },
      risk_now: { ...T2.risk_now, stop: 529.8, stop_source: 'MIA_RULE' } };
    const [label, text] = levelRow(ruleLevels(p).rows.find(r => r.key === 'stop'));
    expect(label).toBe('Stop in force (rule)');
    expect(text).toMatch(/^529\.80 · −19\.10 pts from entry 548\.90 · /);
  });
  it('15:15 TIME EXIT is critical; the MIS square-off shows for MIS only; F&O close from the payload', () => {
    const mis = timeState(T3, ist('15:20:00'), config);
    expect(mis).toMatchObject({ tier: 'critical', word: 'TIME EXIT' });
    expect(mis.line).toBe('plan exit 15:15 · Zerodha MIS square-off 15:26 (MIS only) · F&O close 15:40');
    const nrml = timeState(T2, ist('15:00:00'), config);
    expect(nrml).toMatchObject({ tier: 'action', word: 'PLAN EXIT IN 15 MIN' });
    expect(nrml.line).not.toMatch(/MIS square-off 15:26/);
    expect(timeState(T2, ist('11:00:00'), config).tier).toBeNull();
  });
  it("review: the Tracker's checks as sent (T-1525); the page judges no rule, and a leg without a review is NOT REVIEWED", () => {
    const bad = closedReview(C2);
    expect(bad.broken.map(c => c.id)).toEqual(['exitStop']);
    expect(bad.learn).toMatch(/Exit past the stop cost ₹312\.00 \(0\.30 trade R\)/);
    expect(rowChip({ kind: 'closed', p: C2 }, ctxFor()).word).toBe('RULE BROKEN');
    const good = closedReview(C1);
    expect(good.broken).toEqual([]);
    expect(good.learn).toBe('Nothing broken.');
    expect(good.checks).toBe(C1.review.checks);   // the same objects: nothing recomputed in the browser
    // the old page re-judged the times itself; a late entry with the Tracker's review unchanged stays as the Tracker says
    expect(closedReview({ ...C1, exit_at: at('15:22:00'), entry_at: at('15:16:00') }).broken).toEqual([]);
    const none = { ...C1, review: undefined };
    expect(closedReview(none)).toMatchObject({ checks: [], broken: [], available: false });
    expect(rowChip({ kind: 'closed', p: none }, ctxFor())).toMatchObject({ word: 'NOT REVIEWED', why: 'notReviewed' });
  });
  it('T-1525: the Rule broken KPI counts each closed trade once (it counted closed rows twice)', () => {
    const lanes = buildLanes({ positions: { items: [] }, trades: { items: [C1, C2] }, now: NOW });
    expect(ruleCounts(lanes, ctxFor())).toEqual({ broken: 1, noStop: 0 });
  });
  it('T-1525: one closed trade (an overnight hold) shows the same checks on Trades and on the Desk', () => {
    const overnight = { ...C2, product: 'NRML', review: { ...C2.review, checks: C2.review.checks.map(c => (c.id === 'plan'
      ? { ...c, status: 'N/A', detail: 'held overnight (NRML: shown, not judged)' } : c)) } };
    const trades = closedReview(overnight).checks.map(c => [c.label, c.status, c.detail]);
    const desk = DESK_FMT.reviewLines(overnight.review).lines.filter(l => !['Rules broken', 'To learn'].includes(l.k));
    expect(desk.map(l => l.k)).toEqual(trades.map(([label]) => label));
    expect(desk.map(l => l.v)).toEqual(trades.map(([, status, detail]) => `${{ KEPT: 'kept', BROKEN: 'broken' }[status] || status}: ${detail}`));
    expect(desk.find(l => l.k.startsWith('Exit before the plan time')).v).toBe('N/A: held overnight (NRML: shown, not judged)');
  });
  it('rule adherence and trade-R buckets count only measured trades', () => {
    const rows = ruleAdherence([C1, C2]);
    expect(rows.find(r => r.id === 'exitStop')).toMatchObject({ kept: 1, n: 2 });
    expect(rows.find(r => r.id === 'chase')).toMatchObject({ n: 0, unavailable: 0 });   // N/A: not counted
    expect(rows.find(r => r.id === 'size')).toMatchObject({ n: 0, unavailable: 2 });
    expect(rows.find(r => r.id === 'window')).toMatchObject({ label: 'Entry inside the entry window', kept: 2, n: 2 });
    const b = rBuckets([C1, C2, { ...C1, id: 'X', r_net: null }]);
    expect(b.rows.map(r => r.n)).toEqual([1, 0, 0, 1, 0]);
    expect(b.unknown).toBe(1);
  });
});

describe('calendar from the served session schedule', () => {
  it('1 Oct 2026 is a Thursday, 2 Oct an NSE holiday, 3 Oct a Saturday; P&L there is flagged, not drawn', () => {
    const weeks = tradingMonth('2026-10', config.schedule, [{ date: '2026-10-01', net_pnl: 500, n_trades: 1 }, { date: '2026-10-03', net_pnl: 100, n_trades: 1 }]);
    expect(weeks[0].slice(0, 3)).toEqual([null, null, null]);
    expect(weeks[0][3]).toMatchObject({ date: '2026-10-01', kind: 'trading', net: 500 });
    expect(weeks[0][4]).toMatchObject({ date: '2026-10-02', kind: 'holiday' });
    expect(weeks[0][5]).toMatchObject({ date: '2026-10-03', kind: 'weekend', conflict: true });
  });
  it('T-1664: Muhurat Sun 8 Nov 2026 is a special trading session, not a weekend data problem', () => {
    const weeks = tradingMonth('2026-11', config.schedule, [{ date: '2026-11-08', net_pnl: 250, n_trades: 1 }]);
    const day = weeks.flat().find(c => c?.date === '2026-11-08');
    expect(day).toMatchObject({ kind: 'special', net: 250, conflict: false });
    expect(weeks.flat().find(c => c?.date === '2026-11-07')).toMatchObject({ kind: 'weekend' });
    // a day the schedule reader cannot answer is unverified, never guessed from the weekday
    const unread = { ...config.schedule, session_days: { days: {}, special: {} } };
    expect(tradingMonth('2026-11', unread, []).flat().find(c => c?.date === '2026-11-09')).toMatchObject({ kind: 'unverified' });
    const html = renderToStaticMarkup(<TradingCalendar months={['2026-11']} schedule={config.schedule} calendar={{days: [{ date: '2026-11-08', net_pnl: 250, n_sells: 1 }]}} />);
    expect(html).toContain('data-kind="special"');
    expect(html).not.toContain('P&amp;L on a non-trading day');
  });
  const booked = {
    days: [{date: '2026-11-05', gross: 1000, charges: 100, net_pnl: 900, n_sells: 3, n_part_sales: 2, n_unpriced: 1, n_charges_unknown: 0, n_older: 0},
      {date: '2026-11-06', gross: 500, charges: 50, net_pnl: 450, n_sells: 1, n_part_sales: 0, n_unpriced: 0, n_charges_unknown: 0, n_older: 1}],
    months: [{month: '2026-11', gross: 1500, charges: 150, net_pnl: 1350, n_unpriced: 1, days: 2}],
    open_today: {date: '2026-11-06', gross: 29073.25, open_legs: 8, label: 'open legs now, not booked'},
  };
  it('T-3089: a cell is booked after charges; its tooltip names gross, charges and part-sales; an unknown price shows the known part', () => {
    const html = renderToStaticMarkup(<TradingCalendar months={['2026-11']} schedule={config.schedule} calendar={booked} />);
    expect(html).toContain('2026-11-05: booked after charges');
    expect(html).toMatch(/gross \+?₹?1,000/);
    expect(html).toMatch(/charges ₹?100/);
    expect(html).toContain('2 part-sales included');
    expect(html).toContain('1 unpriced');
    expect(html).toContain('older record');
  });
  it('T-3089: today alone carries the open-leg figure, labelled and apart from the booked figure', () => {
    const cells = tradingMonth('2026-11', config.schedule, booked.days, booked.open_today).flat();
    expect(cells.find(c => c?.date === '2026-11-06')).toMatchObject({net: 450, open: {gross: 29073.25}});
    expect(cells.find(c => c?.date === '2026-11-05').open).toBeNull();
    const html = renderToStaticMarkup(<TradingCalendar months={['2026-11']} schedule={config.schedule} calendar={booked} />);
    expect(html.match(/data-testid="calendar-open"/g)).toHaveLength(1);
    expect(html).toContain('not booked until sold');
  });
  it('T-3089: the month total is the served sum of the cells; fills that cannot be read are said', () => {
    const html = renderToStaticMarkup(<TradingCalendar months={['2026-11']} schedule={config.schedule} calendar={{...booked, reason: 'your recorded fills could not be read now'}} />);
    expect(html).toContain('data-testid="calendar-month-total"');
    expect(html).toMatch(/booked after charges \+?₹?1,350/);
    expect(html).toContain('your recorded fills could not be read now');
  });
});

describe('one Trades layout (T-1198: the v1 page and its ?pt= switch are retired)', () => {
  const store = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), m }; };
  it('a throwing localStorage never breaks the learn preference', () => {
    const bad = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('denied'); } };
    expect(readLearn(bad)).toBe(false);
    expect(() => writeLearn(true, bad)).not.toThrow();
    const s = store();
    writeLearn(true, s);
    expect(s.m.get(LEARN_KEY)).toBe('on');
  });
  it('T-910: the server renders only the stable placeholder (the layout mounts in the browser)', () => {
    // A server render at the server's clock and zone hydrated other text (React #418/#423/#425). The page after mount
    // is covered by the e2e specs (t1198-v1-retired: ?pt=v1 renders v2).
    const html = renderToStaticMarkup(<AfterMount placeholder={<div data-testid="pt-placeholder" aria-busy="true" />}><p>trades</p></AfterMount>);
    expect(html).toBe('<div data-testid="pt-placeholder" aria-busy="true"></div>');
    expect(renderToStaticMarkup(<AfterMount initialMounted><p>trades</p></AfterMount>)).toBe('<p>trades</p>');
    const page = readFileSync(path.join(here, '../app/personal-trades/page.jsx'), 'utf8');
    expect(page).toMatch(/<AfterMount placeholder=\{<div data-testid="pt-placeholder" aria-busy="true" \/>\}><PersonalTrades config=\{config\} \/><\/AfterMount>/);
    expect(page).not.toMatch(/searchParams/);
  });
});

describe('charts open on demand only', () => {
  const ANALYTICS = {
    period: { name: 'month', from: '2026-10-01', to: '2026-10-08' }, coverage: { trades: 2, sessions: 1 },
    overview: { net_pnl: { value: -331.96, n: 2 }, win_rate: { value: null, n: 2, reason: 'LOW_SAMPLE', min_n: 20 }, max_drawdown: { value: -1410.87, n: 2 } },
    equity: [{ id: 'C2', at: at('09:52:00'), date: D, equity: -1410.87, drawdown: -1410.87 }, { id: 'C1', at: at('10:40:00'), date: D, equity: -331.96, drawdown: -1410.87 }],
    calendar: [{ date: D, net_pnl: -331.96, n_trades: 2, n_unknown: 0 }], behaviour: [], fixes: [], limitations: ['x'],
  };
  it('analytics loads only on the Performance view', () => {
    // T-2507 C: Trades reads no risk-day any more (the money at risk is on each position; the header reads the total)
    expect(readPlan({ view: 'trades' })).toEqual({ positions: true, trades: true, analytics: false });
    expect(readPlan({ view: 'performance' }).analytics).toBe(true);
  });
  it('the loaders fetch only the Tracker positions and risk-day', async () => {
    const urls = [];
    vi.stubGlobal('fetch', vi.fn(async url => { urls.push(String(url)); return { ok: true, status: 200, json: async () => ({ items: [] }) }; }));
    await readDataset('personalPositions');
    await readDataset('riskDay');
    expect(urls).toHaveLength(2);
    expect(urls[0]).toMatch(/\/api\/trades\/personal\/positions\?status=all$/);
    expect(urls[1]).toMatch(/\/api\/ideas\/risk-day$/);
    expect(urls.join(' ')).not.toMatch(/chart|candle|history/i);
  });
  afterEach(() => vi.unstubAllGlobals());
  it('Performance opens the equity and drawdown chart by default (user 8 Oct); R buckets stay on demand; closable', () => {
    const first = renderToStaticMarkup(<Performance data={ANALYTICS} period="month" trades={[C1, C2]} schedule={config.schedule} ctx={ctxFor()} />);
    expect((first.match(/<svg[^>]*role="img"/g) || []).length).toBe(1);
    expect(text(first)).toMatch(/Equity and drawdown\s*Close chart/);
    expect(text(first)).toMatch(/Trade R buckets \(net\)\s*Open chart/);
    const closed = renderToStaticMarkup(<Performance data={ANALYTICS} period="month" trades={[C1, C2]} schedule={config.schedule} ctx={ctxFor()} initialCharts={{ equity: false }} />);
    expect(closed).not.toMatch(/<svg[^>]*role="img"/);
    expect(text(closed)).toMatch(/Open chart/);
    expect(closed).toMatch(/data-testid="equity-table"/);
    expect(text(closed)).toMatch(/Drawdown ₹/);
    expect(text(closed)).not.toMatch(/R \(acct\)|1R/);   // T-885: drawdown in rupees only
    const open = renderToStaticMarkup(<Performance data={ANALYTICS} period="month" trades={[C1, C2]} schedule={config.schedule} ctx={ctxFor()} initialCharts={{ equity: true, buckets: true }} />);
    expect((open.match(/<svg[^>]*role="img"/g) || []).length).toBe(2);
    const phone = renderToStaticMarkup(<Performance data={ANALYTICS} period="month" trades={[C1]} schedule={config.schedule} ctx={ctxFor()} initialCharts={{ equity: true }} noCharts />);
    expect(phone).not.toMatch(/<svg[^>]*role="img"/);
    expect(text(phone)).not.toMatch(/Open chart/);
  });
  it('the trade file draws no chart: "Open chart (F)" is a link to the Live chart page', () => {
    const html = renderToStaticMarkup(<TradeFile row={{ id: 'T2', kind: 'open', p: T2 }} ctx={ctxFor()} />);
    expect(html).not.toMatch(/<svg|<img|<canvas/);
    expect(html).toMatch(/href="\/chart\?symbol=NIFTY"/);
  });
});

describe('the page: owner controls, strip, lanes', () => {
  const positions = { as_of: at('11:44:58'), sync: { last_sync_at: at('11:44:56') }, day: DAY, items: [T2, T3] };
  const lanes = buildLanes({ positions, trades: { items: [C1, C2] }, now: NOW });
  const base = {
    lanes, range: { from: '2026-09-08', to: D }, selectedId: 'T3', view: 'trades', learn: false, viewed: new Set(), errors: {},
  };
  it('lanes: open now, closed today (newest first)', () => {
    expect(lanes.open.map(r => r.id)).toEqual(['T2', 'T3']);
    expect(lanes.closedToday.map(r => r.id)).toEqual(['C1', 'C2']);
  });
  it('live rows put the newest open first and retain expired rows in newest-first history', () => {
    const older = {...T2, id: 'OLDER', opened_at: at('09:10:00')};
    const newer = {...T2, id: 'NEWER', opened_at: at('10:10:00')};
    const expired = {...C1, id: 'EXPIRED', status: 'EXPIRED', exit_at: null, expired_at: at('11:00:00')};
    const sorted = buildLanes({positions: {items: [older, newer]}, trades: {items: [C1, expired]}, now: NOW});
    expect(sorted.open.map(r => r.id)).toEqual(['NEWER', 'OLDER']);
    expect([...sorted.closedToday, ...sorted.earlier].map(r => r.id)).toEqual(['EXPIRED', 'C1']);
  });
  it('open P&L header uses the same open-leg snapshot as the trade file, not the stale day aggregate', () => {
    const onlyOpen = {...T2, pnl: 143, unrealised: 143, open_pnl: 143, gross_since_entry: 143};
    const strip = stripFigures({day: {...DAY, unrealised: 578.5, open_legs: 1}, positions: [onlyOpen], phone: false, now: NOW});
    expect(strip.open.value).toBe(143);
    expect(strip.open.count).toBe(1);
  });
  it('PC: strip UNAVAILABLE with the named position, Sync now and Set my stop render', () => {
    const strip = stripFigures({ day: DAY, positions: positions.items, riskDay: RISK_DAY_NO_STOP, sync: positions.sync, phone: false, now: NOW, staleSeconds: 30 });
    const kpis = tradesKpis({day: DAY, strip, lanes: base.lanes, ctx: ctxFor({strip}), riskDay: RISK_DAY_NO_STOP});
    const html = renderToStaticMarkup(<PersonalTradesView {...base} kpis={kpis} strip={strip} ctx={ctxFor({ strip })} />);
    const t = text(html);
    // T-2507 C: the money at risk is on each open row and its total in the header; cash is the Desk's Size card
    expect(html).not.toMatch(/data-testid="strip-risk"/);
    expect(t).not.toMatch(/Daily budget|1R|R \(acct\)|Loss if every stop fills|Kite cash/);
    expect(kpis.find(k => k.id === 'openpnl')).toMatchObject({label: 'Open P&L', value: '+₹1,050', change: '2 open'});
    expect(kpis.map(k => k.id)).toEqual(['net', 'openpnl', 'wonlost', 'giveback', 'broken']);
    expect(t).not.toMatch(/advisory limit/);
    expect(t).toMatch(/Check against Kite: not available/);
    expect(t).toMatch(/Sync now/);
    expect(t).toMatch(/NO STOP/);   // the row chip; Set my stop is on the At the stop card (TradeFile tests)
    expect(t).toMatch(/MIS/);
    expect(t).not.toMatch(/limit 5|Per-trade budget/);
  });
  it('tones the reconcile chip from the fast reconcile state', () => {
    const strip = stripFigures({day: DAY, positions: positions.items, riskDay: RISK_DAY_NO_STOP, sync: positions.sync, phone: false, now: NOW, staleSeconds: 30});
    const kpis = tradesKpis({day: DAY, strip, lanes: base.lanes, ctx: ctxFor({strip})});
    const render = kite => renderToStaticMarkup(<PersonalTradesView {...base} kpis={kpis} strip={strip} ctx={ctxFor({strip, kite})} />);
    expect(render({state: 'match', short: 'Reconcile: match', text: 'Reconcile: match', title: 'same figures'}))
      .toMatch(/data-testid="reconcile-state" data-state="match" data-tone="ok"/);
    expect(render({state: 'unavailable', short: 'Reconcile: not available', text: 'Reconcile: not available', title: 'positions not read'}))
      .toMatch(/data-testid="reconcile-state" data-state="unavailable" data-tone="act"/);
  });
  it('former phone viewer flags do not hide controls or details from the authenticated owner', () => {
    const strip = stripFigures({ day: DAY, positions: [C1, C2], riskDay: null, sync: positions.sync, now: NOW });
    const html = renderToStaticMarkup(<PersonalTradesView {...base} kpis={tradesKpis({day: DAY, strip, lanes: base.lanes, ctx: ctxFor({strip})})} strip={strip} phone ctx={ctxFor({ strip })} />);
    const t = text(html);
    expect(html).not.toContain('data-phone');
    expect(t).not.toContain('Read-only (remote)');
    expect(t).toMatch(/Sync now/);
    expect(t).not.toContain('PC only');
    expect(t).toMatch(/Net today.*−₹332/);   // C1 + C2 net today, the KPI (Copy Kite symbol is on the selected trade's head)
  });
  it('every backend gap is listed with a ticket', () => {
    expect(BACKEND_TICKETS.map(t => t.id)).toEqual(['T-391.3', 'T-391.BE1', 'T-391.BE2', 'T-391.BE3', 'T-391.BE4', 'T-391.BE5', 'T-391.BE6']);
  });
  it('changed numbers cue once per second without changing the day-direction tone', () => {
    expect(tickFlash('10', '11', 0, 1000)).toBe('up');
    expect(tickFlash('11', '10', 0, 1000)).toBe('down');
    expect(tickFlash('−₹22.00', '−₹17.00', 0, 1000)).toBe('up');
    expect(tickFlash('−₹17.00', '−₹22.00', 0, 1000)).toBe('down');
    expect(tickFlash('same', 'changed', 0, 1000)).toBe('neutral');
    expect(tickFlash('10', '10', 0, 1000)).toBeNull();
    expect(tickFlash('10', '11', 500, 1000)).toBeNull();
    expect(tickFlash('10', '11', 0, 1000, false)).toBeNull();
  });
  it('initial positions use fixed-size skeletons and post-close sync says closed, not stale', () => {
    // F&O trades to 15:40 since 3 Aug 2026 (session_schedule.yaml), so the old "closed · last 15:30" named the wrong close
    const closed = Date.parse('2026-10-08T15:45:00+05:30');
    const market = marketSession(config, closed);
    expect(market).toMatchObject({ state: 'closed', closed: true, phase: 'CLOSED' });
    expect(market.title).toMatch(/^F&O closed at 15:40 today; next session Fri 9 Oct/);
    const strip = stripFigures({day: DAY, positions: [], sync: {last_sync_at: at('15:39:56')}, phone: false, now: closed, staleSeconds: 30, market});
    expect(strip.stale).toBe(false);
    const kpis = tradesKpis({day: DAY, strip, lanes: base.lanes, ctx: ctxFor({strip, now: closed}), loading: true});
    const html = renderToStaticMarkup(<PersonalTradesView {...base} kpis={kpis} strip={strip} loading now={closed} ctx={ctxFor({strip, now: closed})} />);
    expect(html).not.toMatch(/data-kpi-ready/);   // the KPI strip keeps its size, values say "…" until the read answers
    expect(html).toMatch(/data-testid="personal-list-skeleton"/);
    expect(text(html)).toMatch(/Fills synced 15:39 · market closed/);
    expect(text(html)).not.toMatch(/STALE|last 15:30/);
  });
  it('owner 17 Oct: a Saturday is outside the session, so old fills read "market closed", never STALE', () => {
    const saturday = Date.parse('2026-10-17T11:12:00+05:30');
    const market = marketSession(config, saturday);
    expect(market).toMatchObject({ state: 'closed', closed: true, phase: 'WEEKEND' });
    expect(market.title).toMatch(/^Weekend: no NSE session today; next session Mon 19 Oct/);
    const sync = { last_ok_sync_at: new Date(Date.parse('2026-10-17T11:08:00+05:30')).toISOString() };
    const strip = stripFigures({ day: DAY, positions: [T2], sync, now: saturday, staleSeconds: 30, market });
    expect(strip).toMatchObject({ stale: false, marketClosed: true });
    // the old page judged the session by the clock alone (11:12 < 15:30 = "in session") and printed STALE
    expect(stripFigures({ day: DAY, positions: [T2], sync, now: saturday, staleSeconds: 30 }).stale).toBe(true);
    const lanes = buildLanes({ positions: { items: [T2] }, trades: { items: [] }, now: saturday });
    const t = text(renderToStaticMarkup(<PersonalTradesView {...base} lanes={lanes} strip={strip} now={saturday} ctx={ctxFor({ strip, now: saturday })} />));
    expect(t).toContain('Fills synced 11:08 · market closed');
    expect(t).not.toMatch(/STALE/);
    // in session the same age is STALE; an unreadable schedule never claims closed (safe side)
    const thursday = Date.parse('2026-10-08T11:12:00+05:30');
    expect(marketSession(config, thursday)).toMatchObject({ state: 'open', closed: false });
    expect(marketSession(null, saturday)).toMatchObject({ state: 'unknown', closed: false });
    const holiday = (config.calendar?.holidays || []).find(d => d >= '2026-10-01' && new Date(`${d}T12:00:00+05:30`).getUTCDay() % 6 !== 0);
    if (holiday) expect(marketSession(config, Date.parse(`${holiday}T11:00:00+05:30`))).toMatchObject({ phase: 'HOLIDAY', closed: true });
  });
  it('a degraded Kite read is never presented as a confirmed empty open-trades list', () => {
    const lanes = buildLanes({positions: {items: []}, trades: {items: []}, now: NOW});
    const notice = positionSyncNotice({last_sync_status: 'DEGRADED', last_ok_sync_at: null});
    const html = renderToStaticMarkup(<PersonalTradesView {...base} lanes={lanes} positionsNotice={notice} strip={stripFigures({positions: [], now: NOW})} ctx={ctxFor()} />);
    expect(text(html)).toContain('An empty list does not confirm that no trades are open');
    expect(text(html)).not.toContain('No open positions. Nothing open right now');
    expect(positionSyncNotice({last_sync_status: 'DEGRADED', last_ok_sync_at: at('11:30:00')})).toContain('Showing the last successfully read rows');
    expect(positionSyncNotice({last_sync_status: 'OK'})).toBeNull();
  });
});

describe('T-550 position price source', () => {
  it('a last stream trade names its age (T-1720: the Tracker word, its label the title)', () => {
    expect(positionPriceStatus({price_source: 'KITE_WS_TICK_LAST', price_state: 'last trade', price_at: at('11:44:50'),
      price_label: 'last trade 11:44:50 · Kite stream (no trade since)'}, {stream: {connected: true}}, NOW))
      .toEqual({text: 'last trade · 10 s old', delayed: false, title: 'last trade 11:44:50 · Kite stream (no trade since)'});
  });

  it('REST or a down stream is labelled delayed', () => {
    expect(positionPriceStatus({price_source: 'KITE_REST_POSITIONS', price_state: 'delayed', price_at: at('11:44:50')},
      {stream: {connected: false}}, NOW)).toEqual({text: 'delayed · 10 s old', delayed: true});
  });

  it('shows the position price source beside LTP in the trade file', () => {
    const p = {...T2, price_source: 'KITE_WS_TICK_LAST', price_state: 'last trade', price_at: at('11:44:50')};
    const html = text(renderToStaticMarkup(<TradeFile row={{id: p.id, kind: 'open', p}} ctx={ctxFor({priceQuote: {stream: {connected: true}}})} />));
    expect(html).toContain('LTP (premium) 131.60 · last trade · 10 s old');
  });
});

// T-391.BE1 / BE3: the Tracker's per-fill list and exit source (SIMULATED payloads in the Tracker's shape).
describe('Kite fills table and exit source from the Tracker (T-391.BE1, T-391.BE3)', () => {
  const FILLS = [
    { time: at('10:02:00'), side: 'BUY', qty: 65, price: 80.75, trade_id: 'T100', order_id: 'O1', effect: 'OPEN' },
    { time: at('10:40:05'), side: 'SELL', qty: 65, price: 98.30, trade_id: 'T101', order_id: 'O2', effect: 'CLOSE' },
  ];
  const late = { ...C1, exit_at: at('15:27:00') };   // MIS, closed after the 15:26 F&O MIS square-off
  it('a payload with fills renders the table; an older payload keeps the UNAVAILABLE placeholder', () => {
    const ft = fillsTable({ fills: FILLS, fill_count: 2 });
    expect(ft.available).toBe(true);
    expect(ft.rows.map(r => [r.time, r.side, r.qty, r.price, r.tradeId, r.effect])).toEqual([
      ['10:02:00', 'BUY', '65', '80.75', 'T100', 'entry'], ['10:40:05', 'SELL', '65', '98.30', 'T101', 'exit']]);
    const html = renderToStaticMarkup(<TradeFile row={{ id: 'C1', kind: 'closed', p: { ...C1, fills: FILLS, fill_count: 2 } }} ctx={ctxFor()} />);
    expect(html).toMatch(/data-testid="fills-table"/);
    expect(text(html)).toMatch(/2 Kite fills/);
    expect(text(html)).toMatch(/10:40:05 SELL 65 98\.30 exit T101 O2/);
    expect(text(html)).not.toMatch(/your trade record has the leg totals, not each fill/);
    const old = text(renderToStaticMarkup(<TradeFile row={{ id: 'C1', kind: 'closed', p: C1 }} ctx={ctxFor()} />));
    expect(old).toMatch(/Kite fills table: Not available: your trade record has the leg totals, not each fill/);
    const openHtml = text(renderToStaticMarkup(<TradeFile row={{ id: 'T2', kind: 'open', p: { ...T2, fills: [FILLS[0]], fill_count: 1 } }} ctx={ctxFor()} />));
    expect(openHtml).toMatch(/1 Kite fill \(/);
    // a payload that says why there are no fills shows that reason
    expect(fillsTable({ fills: null, fills_reason: 'fills not stored for this leg' }).text).toMatch(/Not available: fills not stored for this leg/);
  });
  it('T-2809: a carried leg lists its entry fill of an earlier session with that session date', () => {
    const carried = { time: '2026-11-03T08:12:13+00:00', side: 'BUY', qty: 65, price: 66.2, trade_id: 'T9', order_id: 'O9',
      effect: 'OPEN', session: '2026-11-03', carried: true };
    const ft = fillsTable({ fills: [carried, FILLS[1]], fill_count: 2 });
    expect(ft.rows.map(r => [r.time, r.effect])).toEqual([['3 Nov 13:42:13', 'entry (3 Nov session)'], ['10:40:05', 'exit']]);
  });
  it('exit source: broker square-off is stated with its charge; your order drops the "possibly"; UNKNOWN keeps it with the reason', () => {
    const broker = { ...late, exit_source: 'BROKER_MIS_SQUARE_OFF', square_off_charge: { total: 59, orders: 1, rupees_per_order: 50, gst_pct: 18 } };
    expect(squareOffFact(broker, config)).toBe('Exit by broker MIS square-off (Kite order placed by someone other than your account) · square-off charge ₹59.00 (1 order × ₹50 + 18% GST, broker_rules.yaml) is in the net');
    expect(squareOffFact({ ...late, exit_source: 'YOUR_ORDER' }, config)).toBeNull();
    const unknown = squareOffFact({ ...late, exit_source: 'UNKNOWN', exit_source_reason: 'Kite fills carry no placed_by' }, config);
    expect(unknown).toMatch(/possibly an exit by broker square-off \(Exit source not known: Kite fills carry no placed_by\)/);
    expect(unknown).not.toMatch(/T-391\.BE3/);
    // older payload (no exit_source): the placeholder stays
    expect(squareOffFact(late, config)).toMatch(/Not available: exit source not recorded\)/);
    expect(exitSourceOf(C1)).toBeNull();
    const html = text(renderToStaticMarkup(<TradeFile row={{ id: 'C1', kind: 'closed', p: { ...C1, exit_source: 'YOUR_ORDER' } }} ctx={ctxFor()} />));
    expect(html).toMatch(/Exit source Exit by your order \(Kite order placed by your account\)/);
  });
});

// T-587 keeps key figures and the price ladder visible, with the full sentence available as an info tooltip.
describe('trade file reads in one look (key figures, summary tooltip, Details closed)', () => {
  it('formats dates in the short day-month form without a leading zero', () => {
    expect(shortIstDay('2026-09-09T10:02:00+05:30')).toBe('9 Sep');
    expect(shortIstDay(null)).toBeNull();
  });
  it('closed trade: the full sentence leads the Result card; six labelled key figures; the ladder', () => {
    expect(closedSentence(C2)).toBe('You bought 1 lot (65 qty) of NIFTY 13th w OCT 25150 CE at ₹92.60 and sold at ₹71.80 — loss ₹1,410.87 after charges (₹58.87 charges (broker charges incl. square-off); −1.36 trade R).');
    const html = renderToStaticMarkup(<TradeFile row={{ id: 'C2', kind: 'closed', p: C2 }} ctx={ctxFor()} />);
    expect(html).toMatch(/data-testid="trade-sentence">You bought 1 lot \(65 qty\) of NIFTY 13th w OCT 25150 CE/);
    expect(keyCards(C2, { open: false }).map((c) => c.label)).toEqual(['Entry premium ₹', 'Exit premium ₹', 'Stop at entry ₹', 'Target ₹', 'P&L', 'Trade R']);
    expect(keyCards(C2, { open: false }).find((c) => c.key === 'pnl')).toMatchObject({ value: '−₹1,410.87', sub: 'net after ₹58.87 charges', tone: 'down' });
    expect(priceLadder(C2, { open: false }).map((r) => r.label)).toEqual(['Target 3', 'Target 2', 'Target 1', 'Entry', 'Stop at entry', 'Exit', 'Rule stop on NIFTY']);
    expect(text(html)).toMatch(/You kept \d+ rules? and broke 1 \(exit at or before the stop\)/);
    expect(html).not.toMatch(/<svg|<img|<canvas/);
  });
  it('without charges or a stop: UNKNOWN with its reason, never zero', () => {
    const bare = { ...C1, charges_since_entry: null, charges_since_entry_reason: 'not sent', net_since_entry: null, net_since_entry_reason: 'charges unavailable', r_net: null, r_gross: null, costs: null, stop: null };
    expect(closedSentence(bare)).toBe('You bought 1 lot (65 qty) of NIFTY 13th w OCT 25050 PE at ₹80.75 and sold at ₹98.30 — profit ₹1,140.75 before charges · FIFO fills (charges not available: not sent; trade R not known: no stop recorded at entry).');
    expect(keyCards(bare, { open: false }).find((c) => c.key === 'stop')).toMatchObject({ value: 'Not known', unknown: true });
  });
  it('open trade: price now, open P&L before charges, and the loss at the stop in plain words', () => {
    expect(openSentence(T2)).toBe('You currently hold 1 lot (65 qty) of NIFTY 13th w OCT 25200 CE at ₹118.20 (average). It is now ₹131.60 — open profit ₹871.00 before charges (+1.31 trade R).');
    expect(riskSentence(T2).text).toBe('If the price falls to your stop ₹104.00, you lose about ₹980.40 including charges.');
    expect(riskSentence(T3)).toMatchObject({ text: 'No stop is set, so the possible loss cannot be measured and no stop alert can fire.', unknown: true });
    expect(openSentence(T2, { stale: true, lastSync: at('11:30:00') })).toMatch(/It was ₹131\.60 at 11:30 \(STALE\)/);
    const html = renderToStaticMarkup(<TradeFile row={{ id: 'T2', kind: 'open', p: T2 }} ctx={ctxFor()} />);
    expect(html).toMatch(/data-testid="risk-sentence"/);
    expect(priceLadder(T2, { open: true }).map((r) => r.key)).toEqual(['t3', 't2', 't1', 'now', 'entry', 'stop0', 'stop', 'invalid']);
  });
  it('open partial-exit sentence describes the current holding and leaves original-size detail to the partial-exit line', () => {
    const reduced = {...E1, quantity: 65, lots: 1, lot_size: 65, max_quantity: 780, realised: 1484.62};
    expect(openSentence(reduced)).toMatch(/^You currently hold 1 lot \(65 qty\) of /);
    expect(partialExit(reduced).text).toMatch(/^held 1 of 12 lots/);
    expect(openSentence(reduced)).not.toContain('You bought');
  });
  it('At the stop says the rupee outcome and trade R; the stop prices are Targets & stop\'s (owner 5 Nov: each fact once)', () => {
    const html = renderToStaticMarkup(<TradeFile row={{id: 'T2', kind: 'open', p: T2}} ctx={ctxFor()} />);
    const stopCard = html.split('<article').find(a => a.includes('data-card="stop"')) || '';
    expect(text(stopCard)).toMatch(/−₹980 if the stop fills/);
    expect(text(stopCard)).toMatch(/Trade R now \+1\.31/);
    expect(stopCard).toMatch(/title="A loss down to the stop at entry is 1 trade R: the risk you planned"/);
    expect(text(stopCard.replace(/<details[\s\S]*?<\/details>/g, ''))).not.toMatch(/Your stop at entry was|₹108\.00/);   // old: repeated the ladder
    expect(text(html)).toMatch(/Stop at entry 108\.00/);                       // the ladder (Targets & stop) keeps it
    expect(text(html)).not.toContain('a loss to there');
  });
  it('every card leads with one sentence; the long material is inside a closed Details; NO STOP and Set my stop are never hidden', () => {
    const html = renderToStaticMarkup(<TradeFile row={{ id: 'T2', kind: 'open', p: T2 }} ctx={ctxFor()} />);
    expect(html).toMatch(/data-testid="step-lead"/);
    expect(html).toMatch(/data-testid="levels-lead"/);
    expect(html).toMatch(/data-testid="trade-lead"/);
    expect(html).not.toMatch(/<details[^>]* open/);   // closed by default
    const details = html.match(/<details[\s\S]*?<\/details>/g) || [];
    expect(details.length).toBeGreaterThanOrEqual(2);
    expect(html).toMatch(/Alert · none: this is your trade, not a MarketMind alert \(Not available: your trade record sends no alert or idea link for personal legs\)/);   // the reason is kept, the ticket id is not (T-1506)
    expect(details.join(' ')).toMatch(/Kite fills table: Not available/);
    const t3 = renderToStaticMarkup(<TradeFile row={{ id: 'T3', kind: 'open', p: T3 }} ctx={ctxFor()} />);
    const outside = t3.replace(/<details[\s\S]*?<\/details>/g, '');
    expect(outside).toMatch(/data-testid="set-stop"/);
    expect(text(outside)).toMatch(/NO STOP/);
    expect(text(outside)).toMatch(/No stop/);
    expect(outside).toMatch(/title="No stop is set, so the possible loss cannot be measured/);   // the sentence is the tooltip
  });
  it('words a beginner needs are explained in one line each; no advice wording', () => {
    const all = [...termsFor(C2, { open: false }), ...termsFor(T2, { open: true })];
    expect(all.map(([k]) => k)).toEqual(['Trade R', 'Stop at entry', 'Charges', 'MAE / MFE', 'Trade R', 'Stop at entry', 'Risk at the stop']);
    expect(JSON.stringify(all)).not.toMatch(/1R|R \(acct\)/);
    const words = [closedSentence(C2), openSentence(T2), riskSentence(T2).text, ...all.map(([, v]) => v)].join(' ');
    expect(words).not.toMatch(/\b(approve|you should|recommend|place an order)\b/i);
    expect(ruleTally([{ status: 'KEPT', label: 'A' }, { status: 'BROKEN', label: 'Exit at or before the stop' }, { status: 'UNAVAILABLE', label: 'C' }]))
      .toBe('You kept 1 rule and broke 1 (exit at or before the stop); 1 could not be checked (c).');
  });
  // T-2929 (live 6 Nov MUTHOOTFIN 2850 CE "kept 4, broke 1, 1 could not be checked", no chase check in sight): the one
  // unchecked is the size check; a kept chase check has no tag, so the result card says it in words
  it('T-2929 names what could not be checked and says a linked trade\'s chase check', () => {
    const checks = [{id: 'chase', status: 'KEPT', label: 'Fill within the chase limit 5%', detail: "fill 72.08 vs the idea's entry 88.50 (18.6% better than the entry)"},
      {id: 'size', status: 'UNAVAILABLE', label: 'Size within the lots the cash allowed', detail: 'sizing at entry is not stored with a closed leg'}];
    expect(ruleTally(checks)).toBe('You kept 1 rule and broke none; 1 could not be checked (size within the lots the cash allowed).');
    expect(chaseLine(checks)).toBe("Fill vs the idea: fill 72.08 vs the idea's entry 88.50 (18.6% better than the entry).");
    expect(chaseLine([{id: 'chase', status: 'N/A', detail: 'personal trade, no alert linked'}])).toBeNull();
  });
});

// T-532 (T-529 audit V2/V3/V5; user 9 Oct: "cards aligned, all the required details on one side and targets on the
// other"): the ladder always has the T3 and invalidation slots, open list rows carry a levels column, option prices are
// labelled as the premium and the underlying spot is a separate (here UNAVAILABLE) line.
describe('T-532 ladder slots, list levels column, premium vs underlying', () => {
  it('ladder: T3 and invalidation keep their slots with "—" and the reason when the rule did not set them', () => {
    const lad = priceLadder(E1, { open: true });
    expect(lad.map((r) => r.key)).toEqual(['t3', 't2', 't1', 'entry', 'now', 'stop', 'invalid']);
    expect(lad.find((r) => r.key === 't3')).toMatchObject({ value: '—', missing: true, note: 'the rule set no T3', rupees: null });
    expect(lad.find((r) => r.key === 'invalid')).toMatchObject({ value: '—', missing: true, note: 'the rule set no stop on the underlying' });
    // levels UNAVAILABLE: every empty slot names the Tracker's reason
    const t2 = priceLadder(T2, { open: true });
    expect(t2.filter((r) => r.missing).map((r) => r.note)).toEqual(Array(4).fill('Rule levels not available: Orchestrator levels unreachable (ConnectError)'));
  });
  it('ladder: T3 and the underlying invalidation shown when the levels have them; invalidation is spot, never in ₹ of the position', () => {
    const full = served({ ...E1, levels: { ...E1.levels, targets: [238, 252, 266.5], underlying_invalidation: 56900 } });
    const lad = priceLadder(full, { open: true });
    expect(lad.map((r) => r.key)).toEqual(['t3', 't2', 't1', 'entry', 'now', 'stop', 'invalid']);
    expect(lad[0]).toMatchObject({ label: 'Target 3', value: '266.50', rupees: '+₹1,695.00' });   // (266.50 − 210) × 30
    expect(lad.at(-1)).toMatchObject({ label: 'Rule stop on BANKNIFTY', value: '56,900.00', rupees: null, note: 'BANKNIFTY spot, not premium', missing: false });
    // a sell is the mirror: targets below the entry, the empty slot below them
    const sell = served({ ...E1, side: 'SELL', avg_price: 200, ltp: 198, levels: { status: 'AVAILABLE', stop: 220, targets: [190, 180] }, risk_now: { ...E1.risk_now, stop: 220 } });
    expect(priceLadder(sell, { open: true }).map((r) => r.key)).toEqual(['stop', 'entry', 'now', 't1', 't2', 't3', 'invalid']);
  });
  it('trade file: the ladder renders every slot; option prices say premium; the underlying spot line says why it is empty', () => {
    const html = renderToStaticMarkup(<TradeFile row={{ id: 'E1', kind: 'open', p: E1 }} ctx={ctxFor()} />);
    for (const k of ['t3', 't2', 't1', 'now', 'entry', 'stop', 'invalid']) expect(html).toMatch(new RegExp(`data-testid="ladder-${k}"`));
    expect(html).toMatch(/data-missing="true" data-testid="ladder-t3"/);
    const t = text(html);
    expect(t).toMatch(/Premium now ₹/);
    expect(t).toMatch(/Level · premium ₹ Price Position · before charges Per lot/);   // owner 5 Nov: gross, said   // T-1472: one header line, rupees per lot added
    expect(t).toMatch(/LTP \(premium\)/);
    expect(underlyingLine(E1, NOW)).toEqual({ text: 'BANKNIFTY spot not available · your trade record has no underlying quote for this leg', title: 'BANKNIFTY spot not available: your trade record has no underlying quote for this leg' });
    const spotE1 = {...E1, underlying_ltp: 56712.4, underlying_as_of: at('11:44:05'), underlying_source: 'SIGNAL_ENGINE'};
    expect(underlyingLine(spotE1, NOW)).toMatchObject({
      text: 'BANKNIFTY spot ₹56,712.40 · 55 s ago',
      title: expect.stringContaining('SIGNAL_ENGINE'),
    });
    expect(underlyingLine({...spotE1, underlying_as_of: null, underlying_reason: 'timestamp unavailable'}, NOW).text).toBe('BANKNIFTY spot ₹56,712.40 · age not known');
    const withSpotHtml = renderToStaticMarkup(<TradeFile row={{ id: 'E1', kind: 'open', p: spotE1 }} ctx={ctxFor()} />);
    expect(withSpotHtml).toMatch(/data-testid="underlying-spot" title="BANKNIFTY spot: underlying price, not the option premium · SIGNAL_ENGINE/);
    expect(text(withSpotHtml)).toMatch(/BANKNIFTY spot ₹56,712\.40 · 55 s ago/);
    // a non-option keeps the plain labels
    const fut = { ...E1, option_type: 'FUT', kind: 'FUTURE' };
    expect(keyCards(fut, { open: true }).find((c) => c.key === 'now')).toMatchObject({ label: 'Now ₹', spot: null });
  });
  it('list: an open card leads with the P&L and the price now, then the stop line; the spot is the Now card\'s', () => {
    expect(stopDistance(E1).text).toBe('Stop 196.00 · 4.4% away');
    expect(stopDistance(T3).text).toBe('No stop');
    const streamedT2 = {...T2, price_source: 'KITE_WS_TICK_LAST', price_state: 'last trade', price_at: at('11:44:50')};
    const spotE1 = {...E1, underlying_ltp: 56712.4, underlying_as_of: at('11:44:05'), underlying_source: 'SIGNAL_ENGINE'};
    const lanes = buildLanes({ positions: { items: [streamedT2, spotE1] }, trades: { items: [C1, C2] }, now: NOW });
    const strip = stripFigures({ day: DAY, riskDay: RISK_DAY_NO_STOP, sync: {}, phone: false, now: NOW });
    const html = renderToStaticMarkup(<PersonalTradesView lanes={lanes} range={{ from: '2026-09-08', to: D }} selectedId="E1" view="trades" viewed={new Set()} errors={{}} strip={strip} phone={false} ctx={ctxFor({ strip, priceQuote: {stream: {connected: true}} })} />);
    expect((html.match(/data-testid="trade-row"/g) || []).length).toBe(4);   // T-1402: Open + Closed today sections
    const row = html.split('</button>').find(r => r.includes('data-row-kind="open"') && r.includes('25200 CE')) || '';
    expect(text(row)).toMatch(/\+₹871 Now ₹131\.60 Stop 104\.00 · \d+\.\d% away/);
    expect(html).not.toMatch(/data-testid="row-underlying-spot"/);
    // the full spot sentence is on the selected trade's Now card ("more"): the cards draw after mount, so render them here
    const e1 = renderToStaticMarkup(<TradeFile row={lanes.open.find(r => r.id === 'E1')} ctx={ctxFor({ strip, priceQuote: {stream: {connected: true}} })} />);
    expect(text(e1)).toMatch(/BANKNIFTY spot ₹56,712\.40 · 55 s ago/);
    expect(html).toMatch(/aria-label="Status and filters" data-testid="pt-status"/);
  });
});


describe('T-798 open-row average bases', () => {
  it('the Kite position average is said only for the matching contract (Fills and orders)', async () => {
    const {kitePositionLine, kiteReconcile} = await import('../components/personal/model.js');
    const p = {id: 'fixture', tradingsymbol: 'NIFTY26O1922900CE', status: 'OPEN', side: 'BUY', quantity: 130, avg_price: 182.025};
    const kite = kiteReconcile({net: [{tradingsymbol: p.tradingsymbol, average_price: 169.4, quantity: 130, buy_quantity: 195, sell_quantity: 65, pnl: -234}]}, {items: [p]});
    expect(kitePositionLine(kite, p)).toContain("all of today's buys; includes 65 sold today");
    expect(kitePositionLine(null, p)).toBeFalsy();
    expect(kitePositionLine(kite, {...p, tradingsymbol: 'OTHER'})).toBeFalsy();
  });
});

// T-855 (owner 16 Oct: the trade file wasted space on N/A boxes and a near-empty side column).
describe('T-855 trade file layout', () => {
  it('an open personal trade: the steps that do not apply are one line each in the money card, never a box', () => {
    const html = renderToStaticMarkup(<TradeFile row={{ id: 'T3', kind: 'open', p: T3 }} ctx={ctxFor()} />);
    const chips = (html.match(/data-testid="na-steps"[\s\S]*?<\/ul>/) || [''])[0];
    expect(text(chips)).toMatch(/Alert · none: this is your trade, not a MarketMind alert.*Evidence · not an idea.*Approval · your own trade.*Plan · none set\. Add your stop to start plan alerts\..*Outcome · written when it closes/s);
    expect(html).not.toMatch(/data-state="na"/);
    expect(html).toMatch(/data-testid="trade-events"/);
    expect(html).not.toMatch(/<aside/);
  });
  it('does not call a set personal stop plan missing', () => {
    const html = renderToStaticMarkup(<TradeFile row={{ id: 'T2', kind: 'open', p: T2 }} ctx={ctxFor()} />);
    expect(text(html)).not.toContain('Plan · none set.');
  });
});

// T-2181: on a special session the MIS hint is judged against that day's own cited Zerodha time (config/context
// facts.misToday, T-2180), never the regular F&O time (facts.misFo); without a cited time it says not known. Fixed clock
// Sun 8 Nov 2026 14:30 IST (the served Muhurat session). SIMULATED misToday bodies (a cited 14:20 that differs from the
// regular 15:26 so the old code, which compared with 15:26, misses it).
describe('T-2181 MIS square-off hint on a special session reads facts.misToday', () => {
  const MUHURAT = '2026-11-08';
  const NOW_8NOV = ist('14:30:00', MUHURAT);
  const CITED = { day: MUHURAT, special: true, fo: '14:20', cas_stocks: '14:10', non_cas_stocks: '14:15',
    evidence: [{ url: 'https://zerodha.com/marketintel/bulletin/000000/simulated', title: 'SIMULATED Zerodha bulletin', retrieved: '2026-10-29' }],
    source: 'core/config/broker_rules.yaml zerodha.special_sessions' };
  const cfg = misToday => { const c = configContext(); c.day = MUHURAT; c.facts.misToday = misToday; return c; };
  const leg = { ...C1, entry_at: at('14:06:00', MUHURAT), exit_at: at('14:25:00', MUHURAT) };   // before 15:26, after 14:20
  it('the fixed clock is the served Muhurat session', () => {
    expect(new Date(NOW_8NOV).toISOString()).toBe('2026-11-08T09:00:00.000Z');
    expect(config.schedule.session_days.special[MUHURAT]).toBeTruthy();
  });
  it('a cited special-session time is the one the exit is compared with, with its citation', () => {
    const fact = squareOffFact(leg, cfg(CITED));
    expect(fact).toMatch(/^Closed at 14:25, at or after the Zerodha MIS square-off 14:20 \(Diwali Muhurat trading, SIMULATED Zerodha bulletin\): possibly an exit by broker square-off/);
    expect(squareOffFact({ ...leg, exit_at: at('14:15:00', MUHURAT) }, cfg(CITED))).toBeNull();   // before the cited time
  });
  it('without a cited time it says not known, never the regular 15:26', () => {
    for (const m of [null, undefined, { ...CITED, evidence: [] }, { ...CITED, day: '2026-10-23' }, { ...CITED, fo: null }]) {
      const late = squareOffFact({ ...leg, exit_at: at('15:30:00', MUHURAT) }, cfg(m));
      expect(late).toMatch(/Zerodha MIS square-off time for it is not known/);
      expect(late).not.toMatch(/15:26/);
    }
  });
  it('a regular day keeps the regular F&O time (broker_rules.yaml)', () => {
    expect(squareOffFact({ ...C1, exit_at: at('15:27:00') }, cfg(CITED))).toMatch(/at or after the Zerodha MIS square-off 15:26:/);
    expect(squareOffFact({ ...C1, exit_at: at('15:20:00') }, cfg(CITED))).toBeNull();
  });
});
