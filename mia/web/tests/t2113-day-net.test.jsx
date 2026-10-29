// T-2113 (owner 28 Oct 2026: "My day net is showing wrong values"): Dashboard "My day, net", Trades "Net today" and the
// Desk Today summary show the Tracker's ONE day net (day.day_net: realised + open P&L at the latest price - charges
// paid today), the same digits on every screen, with its own as-of and a stale figure marked STALE.
// Live 28 Oct shape (anonymised): 1 closed leg (net -2,472.37), 3 open legs (two carried from 27 Oct) at -10,822.50,
// charges paid today 171.14 -> day net -13,393.64. The old screens summed the closed legs only and showed -2,472.
import { describe, expect, it } from 'vitest';
import { yourDayView } from '../components/dashboard/model.js';
import { dashboardKpis } from '../components/dashboard/template.js';
import { tradesKpis } from '../components/personal/trades-kpis.jsx';
import { dayNetView, monitorDayNetKpi } from '../lib/personal-trades.js';
import { ageOf } from '../lib/ui-core/age.js';
import M from '../lib/desk-logic/desk-model.js';
import { rankOf } from '../lib/desk-logic/alerts-fx.js';

const AS_OF = '2026-10-28T09:29:58+00:00';            // 14:59:58 IST, the oldest open-leg price
const NOW = Date.parse('2026-10-28T10:30:00+00:00');  // 16:00 IST (fixed clock, after the summary opens)
// V2 (owner 29 Oct): the headline is each leg from its own entry (-10,859.75) - charges; the M2M move apart (m2m)
const DAY_NET = { version: 'DAY_NET_V2', date: '2026-10-28', value: -11030.89, gross: -10859.75, closed_gross: -2400,
  open_gross: -8459.75, m2m: { label: "today's move from the previous close", gross: -13222.5, realised: -2400, unrealised: -10822.5, reason: null },
  charges: 171.14, charges_closed: 72.37, charges_open: 98.77, legs: 4, open_legs: 3, reason: null,
  basis: 'day net = realised today + open P&L today at the latest price - charges paid today', source: 'Trade Tracker: your Kite fills',
  as_of: AS_OF, stale: false, state: 'LIVE', label: 'live' };
// the Tracker day block as sent: the closed-legs-only figures are still there (closed_net), the screens must not use them
const day = (dn = DAY_NET) => ({ date: '2026-10-28', trades: 1, open_legs: 3, entries_today: 2, wins: 0, losses: 1, realised: -2400,
  unrealised: -10822.5, total: -13222.5, costs: 72.37, closed_gross: -2400, closed_net: -2472.37, note: 'gross, FIFO from fills', day_net: dn });
const closedLeg = { key: 'D', name: 'STKC NOV 520 PE', pnl_contract: 'TRACKER_PNL_CONTRACT_V1', pnl_today: -2400, charges_today: 72.37, net_today: -2472.37 };
const monitor = (dn) => ({ as_of: '2026-10-28T10:29:50+00:00', closed_today: { day: day(dn), items: [closedLeg] } });
const dashTile = (dn) => dashboardKpis({ yourDay: yourDayView(monitor(dn)), monitorAsOf: monitor(dn).as_of }).find(k => k.id === 'day');
const tradesTile = (dn) => tradesKpis({ day: day(dn), strip: { lastSync: AS_OF, marketClosed: false, realised: { value: -2472.37 } },
  lanes: { open: [], carried: [], closedToday: [], earlier: [] }, ctx: { now: NOW } }).find(k => k.id === 'net');
const POLICY = { new_idea_sound: { mode: 'top_ranked', until_ist: '14:45', summary_from_ist: '15:45', valid: true },
  daily_summary_from: '15:45', ranking: { available: true, source: 'daily scan' } };

describe('T-2113 one day net on every screen (28 Oct shape)', () => {
  it('Dashboard, Trades and Desk show the same day net, not the closed-legs-only -2,472', () => {
    const dash = dashTile(), trades = tradesTile();
    expect(dash.value).toBe('−₹11,031');
    expect(trades.value).toBe(dash.value);
    const desk = M.dailySummary({ monitor: monitor() }, POLICY, NOW, rankOf);
    expect(desk.mine.net).toBe(-11030.89);
    expect(desk.mine.open).toBe(-8459.75);
    expect(desk.mine.charges).toBe(171.14);
    for (const t of [dash, trades]) expect(JSON.stringify(t.value)).not.toMatch(/2,472/);
  });
  it('every figure carries its source and its own as-of time', () => {
    const dash = dashTile(), trades = tradesTile();
    expect(dash.asOf).toBe(AS_OF);
    expect(trades.asOf).toBe(AS_OF);
    expect(dash.source).toMatch(/day_net/);
    expect(trades.source).toMatch(/day\.day_net/);
    expect(yourDayView(monitor()).partsText).toBe('Day net −₹11,030.89 = Kite positions P&L −Rs 10,860 (closed −Rs 2,400, open −Rs 8,460) − charges Rs 171 paid today (live)');
    expect(yourDayView(monitor()).m2mText).toBe("Today's move from the previous close: −Rs 13,223 before charges (not the day net)");
  });
  it('a stale figure says so (the Tracker verdict), after the close it is labelled closed', () => {
    const stale = { ...DAY_NET, stale: true, state: 'STALE', label: 'stale · price older than 30 s on IDXA NOV 22500 CE' };
    expect(dayNetView(day(stale)).age).toEqual({ asOf: AS_OF, closed: false, stale: true });
    expect(dashTile(stale).stale).toBe(true);
    expect(tradesTile(stale).stale).toBe(true);
    expect(ageOf({ asOf: AS_OF, now: Date.parse(AS_OF) + 1000, staleAfterS: 120, stale: true }).state).toBe('stale');
    expect(dashTile().stale).toBe(false);
    expect(yourDayView(monitor(stale)).sub).toMatch(/stale · price older than 30 s/);
    const closed = { ...DAY_NET, state: 'MARKET_CLOSED', label: 'market closed · last price 15:30' };
    expect(dashTile(closed).closed).toBe(true);
    expect(tradesTile(closed).closed).toBe(true);
  });
  it('29 Oct 00:20 IST (18:50 UTC on the 28th): no read yet today -> no figure, never the 28th shown as today', () => {
    const none = { ...DAY_NET, date: '2026-10-29', value: null, stale: true, state: 'NO_READ_TODAY',
      reason: 'no positions read yet on 2026-10-29 (last read 28 Oct 22:44 IST): today\'s net starts at the first read',
      label: 'no read yet today · last read 28 Oct 22:44 IST' };
    const dash = dashTile(none), trades = tradesTile(none);
    expect(dash.value).toBeNull();
    expect(dash.reason).toMatch(/no positions read yet on 2026-10-29/);
    expect(trades.value).toBeNull();
    expect(trades.reason).toMatch(/no positions read yet/);
  });
  it('live 29 Oct 03:20: off-market the last session\'s kept figure shows on Dashboard, Trades and Desk with "Closed · 28 Oct"', () => {
    // the Tracker block as the fixed Tracker serves it at 03:20 IST on the 29th (calendar day block of the 29th: 0 trades)
    const kept = { ...DAY_NET, state: 'MARKET_CLOSED', stale: false, label: 'Closed · 28 Oct', session: '2026-10-28', kept: true };
    const night = { ...day(kept), date: '2026-10-29', trades: 0, wins: 0, losses: 0 };
    const mon = { as_of: '2026-10-28T22:03:55+00:00', closed_today: { day: night, items: [] } };
    const dash = dashboardKpis({ yourDay: yourDayView(mon), monitorAsOf: mon.as_of }).find(k => k.id === 'day');
    const trades = tradesKpis({ day: night, strip: { lastSync: '2026-10-28T21:26:52+00:00', marketClosed: true },
      lanes: { open: [], carried: [], closedToday: [], earlier: [] }, ctx: { now: NOW } }).find(k => k.id === 'net');
    const desk = monitorDayNetKpi(mon);
    expect(dash.value).toBe('−₹11,031');
    expect(trades.value).toBe(dash.value);
    expect(desk.value).toBe(dash.value);
    for (const t of [dash, trades, desk]) { expect(t.asOf).toBe(AS_OF); expect(t.closed).toBe(true); }
    expect(trades.change).toBe('Closed · 28 Oct');   // the date of the figure, never "0 trades" of the 29th beside it
    expect(desk.change).toBe('Closed · 28 Oct');
    expect(yourDayView(mon).sub).toMatch(/Closed · 28 Oct/);
  });
  it('a day without trades is ₹0 · no trades today on Trades and the Desk; Private for others', () => {
    const none = { ...DAY_NET, value: 0, gross: 0, realised: 0, unrealised: 0, charges: 0, charges_closed: 0, charges_open: 0,
      legs: 0, open_legs: 0, label: 'no trades today · live' };
    const desk = monitorDayNetKpi(monitor(none));
    expect([desk.value, desk.change]).toEqual(['₹0', 'no trades today']);
    expect(tradesTile(none)).toMatchObject({ value: '₹0', change: 'no trades today' });
    expect(monitorDayNetKpi({ private_to_owner: 'owner only' })).toMatchObject({ value: 'Private', reason: 'owner only' });
    expect(monitorDayNetKpi(null, 'timeout').reason).toBe('Orchestrator not answering (timeout)');
  });
  it('an older Tracker without day_net: unknown with a reason, never the closed rows summed here', () => {
    const view = yourDayView({ closed_today: { day: { ...day(), day_net: undefined }, items: [closedLeg] } });
    expect(view.net).toBeNull();
    expect(view.main).toMatch(/sends no day net/);
  });
});

// T-2113 V2 (owner 29 Oct ~16:00: "I am seeing 19603 as my P&L ... the values are wrong on the board"): the live 29 Oct
// Tracker block (3 carried legs closed today + 11 intraday closed + 1 open short): Kite positions P&L 19,603.15 - charges
// 2,671.78 = 16,931.37; the M2M move 27,909.40 (old headline 25,237.62) is a separate, labelled line, never the headline.
describe('T-2113 V2 headline = Kite positions P&L minus charges (29 Oct shape)', () => {
  const V2 = { version: 'DAY_NET_V2', date: '2026-10-29', value: 16931.37, gross: 19603.15, closed_gross: 19612.75, open_gross: -9.6,
    charges: 2671.78, charges_closed: 2647.6, charges_open: 24.18, legs: 15, open_legs: 1, reason: null,
    m2m: { label: "today's move from the previous close", gross: 27909.4, realised: 27919, unrealised: -9.6, reason: null, basis: 'M2M' },
    basis: "Kite positions P&L (from each leg's entry) minus today's charges", source: 'Trade Tracker: your Kite fills',
    as_of: AS_OF, stale: false, state: 'LIVE', label: 'live' };
  const day29 = { ...day(V2), date: '2026-10-29', trades: 14, open_legs: 1, unrealised: -9.6 };
  it('Dashboard, Trades and Desk show 16,931 as the headline, never the M2M 25,238', () => {
    const dash = dashboardKpis({ yourDay: yourDayView({ closed_today: { day: day29, items: [] } }), monitorAsOf: AS_OF }).find(k => k.id === 'day');
    const trades = tradesKpis({ day: day29, strip: { lastSync: AS_OF, marketClosed: false }, lanes: { open: [], carried: [], closedToday: [], earlier: [] }, ctx: { now: NOW } }).find(k => k.id === 'net');
    const desk = monitorDayNetKpi({ closed_today: { day: day29, items: [] } });
    for (const t of [dash, trades, desk]) { expect(t.value).toBe('+₹16,931'); expect(JSON.stringify(t.value)).not.toMatch(/25,23/); }
  });
  it('the secondary line says the M2M move and the charges, apart from the headline', () => {
    const dn = dayNetView(day29);
    expect(dn.partsLine).toBe('Kite positions P&L +Rs 19,603 (closed +Rs 19,613, open −Rs 10) − charges Rs 2,672 paid today');
    expect(dn.m2mLine).toBe("Today's move from the previous close: +Rs 27,909 before charges (not the day net)");
    const kpi = monitorDayNetKpi({ closed_today: { day: day29, items: [] } });
    expect(kpi.source).toContain(dn.partsLine);
    expect(kpi.source).toContain(dn.m2mLine);
    expect(kpi.help).toContain(dn.m2mLine);
    const summary = M.dailySummary({ monitor: { closed_today: { day: day29, items: [] } } }, POLICY, NOW, rankOf);
    expect([summary.mine.net, summary.mine.m2m, summary.mine.charges]).toEqual([16931.37, 27909.4, 2671.78]);
  });
  it('an unknown carried since-entry figure: the headline is unknown with its reason, not the M2M figure', () => {
    const unknown = { ...V2, value: null, gross: null, closed_gross: null,
      reason: 'RELIANCE 26 NOV 1200 CE: the realised part booked in an earlier session is unknown (carried leg)' };
    const kpi = monitorDayNetKpi({ closed_today: { day: { ...day29, day_net: unknown }, items: [] } });
    expect(kpi.value).toBeNull();
    expect(kpi.reason).toMatch(/earlier session is unknown/);
    expect(kpi.source).not.toMatch(/27,909/);   // the M2M line is not put in the headline's place
  });
});
