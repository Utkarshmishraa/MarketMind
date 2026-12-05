import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { breadthView, fromOpen, gapFor } from '../lib/market-day';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { phaseAt } from '../lib/session-phase';
import { dayLabel, dayStatus, hmText } from '../lib/market-calendar.js';
// T-1402: open risk (openRiskView), India VIX (vixView), readiness (readinessLine) and the Needs-you counts
// (criticalAlerts / deskSummary) left the Dashboard: the Market & status panel and the Alert box show them once
// (tests/shell.test.jsx, t1394-shell.spec.ts, t1360-alert-box.spec.ts). Their tests here are replaced, not weakened.
import {
  freshness, movers, indexName, eventsView, deskWaiting,
} from '../components/dashboard/model.js';
import { ageText } from '../lib/ist-format.js';
import { glossaryFor } from '../lib/glossary';
import { DASHBOARD_KPI_HELP } from '../components/dashboard/template.js';
import { buildView, DashboardView, dashboardCards, indexBlockCards, INDEX_BLOCK } from '../components/dashboard/Dashboard.jsx';
import { LAYOUT } from '../lib/ui-layout.js';
import { dashboardKpis } from '../components/dashboard/template.js';
import { DashboardPrint } from './dashboard-print.jsx';
import { DrawerBody, liveChartHref } from '../components/dashboard/ResearchDrawer.jsx';
import LiveValue, {nextTick} from '../components/dashboard/LiveValue.jsx';
import {dashboardPollIntervals} from '../components/dashboard/useDashboardData.js';
import {EventsBody, GlossaryBody, HeatBody, IndexToday} from '../components/dashboard/parts.jsx';
import { phaseCardView } from '../components/dashboard/PhaseCard.jsx';
import { configContext } from './support/config-context.js';
import CardGrid from '../components/ui/CardGrid';
import { DrawerProvider } from '../components/ui/Drawer';

// T-395 Dashboard. Config is the Orchestrator's config/context answer over core's REAL config files (schedule, calendar,
// risk.yaml, ideas.yaml; tests/support/config-context.js, T-1208), so a schedule change moves these phases with it. Market payloads below are SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const { schedule, calendar, staleSeconds, rules } = configContext();
const config = { schedule, calendar, staleSeconds, rules };
const ist = (day, hms) => Date.parse(`${day}T${hms}+05:30`);
const D = '2026-10-08';   // a Thursday trading day in the CAS era
const at = hms => phaseAt(config, ist(D, hms));
// T-1543: the era that covers a day, found by its dates (never by list position: a new era appends to the list)
const eraCovering = (sched, iso) => sched.eras.find(e => e.valid_from <= iso && (!e.valid_to || iso <= e.valid_to));

describe('schedule and config are read, not hard-coded', () => {
  it('parses the real session_schedule.yaml (eras, CAS auction, FO pre-open)', () => {
    // T-1543: the modified F&O pre-open call auction from 7 Sep 2026 (NSE/FAOP/74970) is its own era
    // T-1546: the SEBI 15 Oct 2026 CAS review is its own era from 7 Dec 2026
    expect(schedule.eras.map(e => e.id)).toEqual(['NSE-PRE-CAS', 'NSE-CAS-2026-08', 'NSE-CAS-2026-09', 'NSE-CAS-2026-12']);
    const era = eraCovering(schedule, D);
    expect(era.id).toBe('NSE-CAS-2026-09');
    const cas = era.segments;
    expect(cas.CM_CAS.auction).toEqual(['15:15', '15:35']);
    expect(cas.FO.preopen).toEqual(['09:00', '09:10']);   // order entry to the latest random close
    expect(eraCovering(schedule, '2026-09-04').segments.FO.preopen).toEqual(['09:00', '09:08']);   // older days keep theirs
    expect(cas.INDEX.official_close_known_at).toBe('15:35');
    expect(era.sources.length).toBeGreaterThan(0);
  });
  it('reads the labelled limits from risk.yaml and ideas.yaml', () => {
    // T-874: the owner's opening window is removed; the last entry is the sourced anchor (resolved by the schedule)
    expect(config.rules).toEqual({ lastEntry: 'INDEX.close' });   // T-2122: no openingMinutes
    expect(config.staleSeconds).toBe(120);
  });
  it('moves with the schedule: a shifted auction window moves the freeze', () => {
    const shifted = structuredClone(schedule);
    eraCovering(shifted, D).segments.CM_CAS.auction = ['15:00', '15:20'];
    expect(phaseAt({ ...config, schedule: shifted }, ist(D, '15:05:00')).id).toBe('AUCTION');
    expect(at('15:05:00').id).toBe('SESSION');
  });
  it('has no session-time literal in the v2 component code', () => {
    const dir = path.resolve(here, '../components/dashboard');
    for (const file of readdirSync(dir).filter(f => /\.(js|jsx)$/.test(f))) {
      const src = readFileSync(path.join(dir, file), 'utf8');
      expect(src, file).not.toMatch(/['"`](09:0[08]|09:15|09:30|14:45|15:1[05]|15:2[05]|15:3[05]|15:40)['"`]/);
      expect(src, file).not.toMatch(/\b(555|930|915|945)\b(?![-\w])/);
    }
  });
});

describe('Dashboard live feel', () => {
  it('does not mark the private remote owner view read-only', () => {
    const markup = renderToStaticMarkup(<DashboardPrint view={buildView(inputs(ist(D, '11:00:00')))} ui={ui} set={set} universe={universe} now={ist(D, '11:00:00')} />);
    expect(markup).not.toContain('Read-only (remote)');
  });
  it('flashes only numeric changes and rate-limits each cell to one cue per second', () => {
    expect(nextTick(100, 101, 1000, null)).toEqual({direction: 'up', at: 1000});
    expect(nextTick(101, 99, 1500, 1000)).toBeNull();
    expect(nextTick(101, 99, 2000, 1000)).toEqual({direction: 'down', at: 2000});
    expect(nextTick('UNAVAILABLE', 2, 3000, null)).toBeNull();
    const markup = renderToStaticMarkup(<LiveValue value={101} direction="down">101.00</LiveValue>);
    expect(markup).toContain('data-dir="down"');
  });
  it('preserves the session and closed quote cadences', () => {
    expect(dashboardPollIntervals('SESSION')).toEqual({indices: 5000, companies: 15000});
    expect(dashboardPollIntervals('CLOSED')).toEqual({indices: 60000, companies: 60000});
  });
  it('keeps the final shape while the first answers load: KPIs say loading, the heatmap says so in its card', () => {
    // T-1402: the template reserves the KPI strip and the grid area (CLS 0); the cards are placed once the reads answer
    const heat = renderToStaticMarkup(<HeatBody universe={{name: 'NIFTY 50', items: [], status: 'LOADING'}} groups={[]}
      mode="sector" onOpen={noop} frozen="" fresh={{text: ''}} />);
    expect(heat).toContain('aria-label="Loading companies"');
    const view = buildView(inputs(ist(D, '11:00:00'), { monitor: { data: null, error: '' } }));
    expect(view.cardsPending).toBe(true);
    expect(dashboardKpis(view).find(k => k.id === 'trend').loading).toBe(true);   // the plan has not answered yet
  });
});

describe('phase states', () => {
  it('EARLY before the pre-open, PREOPEN, SESSION, AUCTION, POSTAUCTION, CLOSED', () => {
    expect(at('08:55:00').id).toBe('EARLY');
    expect(at('09:05:00').id).toBe('PREOPEN');
    expect(at('09:15:00').id).toBe('SESSION');   // T-874 / T-2122: no OPENING phase (no opening no-trade window)
    expect(at('09:16:00').id).toBe('SESSION');
    expect(at('13:00:00').id).toBe('SESSION');
    expect(at('15:20:00').id).toBe('AUCTION');
    expect(at('15:37:00').id).toBe('POSTAUCTION');
    expect(at('16:00:00').id).toBe('CLOSED');
  });
  it('takes every boundary from the schedule and risk.yaml', () => {
    const early = at('08:55:00').times;
    expect([hmText(early.preopen[0]), hmText(early.open)]).toEqual(['09:00', '09:15']);
    expect(hmText(at('09:05:00').times.foPreopen[1])).toBe('09:10');
    for (const hms of ['09:16:00', '13:00:00']) {   // T-874
      const t = at(hms).times;
      expect([hmText(t.lastEntry), hmText(t.foCont[1])]).toEqual(['15:15', '15:40']);
    }
    const auction = at('15:20:00').times;
    expect([hmText(auction.auction[0]), hmText(auction.auction[1]), hmText(auction.foCont[1])]).toEqual(['15:15', '15:35', '15:40']);
    const closed = at('16:00:00');
    expect([dayLabel(closed.date), hmText(closed.times.indexCloseKnown), hmText(closed.times.foCloseKnown)]).toEqual(['Thu 8 Oct', '15:35', '15:40']);
  });
  it('holiday and weekend name the next session from market_calendar.json (20 Oct holiday -> Wed 21 Oct)', () => {
    const hol = phaseAt(config, ist('2026-10-20', '10:00:00'));
    expect(hol.id).toBe('HOLIDAY');
    expect(dayLabel(hol.next)).toBe('Wed 21 Oct');
    const sat = phaseAt(config, ist('2026-10-17', '10:00:00'));
    expect(sat.id).toBe('WEEKEND');
    expect(sat.next).toBe('2026-10-19');
  });
  it('fails closed: an unverified year, a missing schedule or a missing opening rule', () => {
    expect(phaseAt(config, ist('2027-01-05', '10:00:00')).id).toBe('UNVERIFIED');
    const none = phaseAt({ ...config, schedule: null }, ist(D, '10:00:00'));
    expect(none.id).toBe('UNVERIFIED');
    expect(none.reason).toContain('session schedule unreadable');
    // T-1641: the day answer is the server reader's (session_days); without it every day is UNVERIFIED
    expect(dayStatus(schedule, '2026-11-08').state).toBe('OPEN');               // Sunday Muhurat session, served
    expect(dayStatus({ ...schedule, session_days: null }, D).state).toBe('UNVERIFIED');
    const noRule = phaseAt({ ...config, rules: { lastEntry: null } }, ist(D, '09:16:00'));
    expect(noRule.id).toBe('SESSION');
    expect(noRule.times.lastEntry).toBeNull();   // the entry cut-off is not known, never assumed
  });
  it('the pre-CAS era has no auction phase', () => {
    expect(phaseAt(config, ist('2026-07-15', '15:20:00')).id).toBe('SESSION');
  });
});

// ── SIMULATED payloads ──────────────────────────────────────────────────────────────────────────────────────────
const indexRow = (symbol, extra = {}) => ({ symbol, name: symbol, last: 25184.3, change: 104.7, percent_change: 0.42, open: 25090, high: 25201, low: 25061,
  previous_close: 25079.6, timestamp: `${D}T11:42:07+05:30`, ...extra });
const insightAt = (ts, extra = {}) => ({ error: '', data: { source: 'KITE_LIVE', orchestrator: { status: 'VALID', observed_at: ts },
  indices: [indexRow('NIFTY', { timestamp: ts, ...extra }), indexRow('BANKNIFTY', { last: 56412.1, change: -101.6, percent_change: -0.18, previous_close: 56513.7, open: 56450, timestamp: ts })],
  vix: { current: 13.12, change: -0.28, percent_change: -2.09 }, breadth: { advances: 31, declines: 18, ratio: 1.72, constituents_quoted: 49 } } });
const item = (symbol, pct, sector, ts = `${D}T15:14:59+05:30`) => ({ symbol, companyName: symbol, sector, currentPrice: 100, dayChangePct: pct, quoteStatus: 'VALID', quoteTimestamp: ts });
const universe = { name: 'NIFTY 50', status: 'OK', error: '', source: 'NSE', items: [item('BEL', 2.05, 'Capital Goods'), item('LT', 1.62, 'Capital Goods'), item('INFY', -1.12, 'IT'), item('TCS', -0.74, 'IT')] };
const option = (id, price, ask, limit = 10, extra = {}) => ({ event_id: id, segment: 'FNO', payload: { price, contract: { display_name: `${id} 1420 CE` } },
  liquidity: { ask, as_of: `${D}T11:42:05+05:30` }, risk_gate: { checks: [{ name: 'premium_chase', limit, status: 'PASS' }] }, ...extra });
const monitor = {
  as_of: `${D}T11:42:00+05:30`, counts: { queue: 3, active: 1, waiting: 0 },
  queue: { items: [option('RELIANCE', 31.2, 30.1), option('HDFCBANK', 10, 11.28), option('SBIN', 5, 5)] },
  alerts: [{ event_id: 'a1', tier: 'critical', name: 'BANKNIFTY 56500 PE' }, { event_id: 'a2', tier: 'critical', name: 'NIFTY 25200 CE' }, { event_id: 'a3', tier: 'info' }],
  active: [{ display_name: 'NIFTY 25200 CE', stop: 80, current_stop: 85, closing: false }],
  closed_today: { day: { trades: 2, closed_net: -331.96, unrealised: 356.75, open_legs: 1, day_net: { version: 'DAY_NET_V2', value: 24.79, gross: 94.79, closed_gross: -261.96, open_gross: 356.75, charges: 70, legs: 3, open_legs: 1, state: 'LIVE', stale: false, as_of: `${D}T11:41:58+05:30`, label: 'live', source: 'Trade Tracker fills' } }, items: [{net_today: -331.96, net_today_basis: 'gross − charges'}] },
};
const ui = { selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', moversSide: 'up', why: '', glossary: false, phoneTab: 'idx', research: '' };
const noop = () => {};
const set = { selected: noop, heatMode: noop, moversBasis: noop, moversSide: noop, why: noop, glossary: noop, phoneTab: noop, research: noop };
const inputs = (now, extra = {}) => ({ config, now, insight: insightAt(`${D}T11:42:07+05:30`), universe, catalogue: { rows: [] },
  monitor: { data: monitor, error: '' }, acks: { data: { acks: [{ key: 'a2', acked: true }] }, error: '' }, risk: { data: null, error: 'HTTP 503' },
  plan: { data: null, error: '' }, today: { data: { checks: [{ name: 'Zerodha session', status: 'PASS' }, { name: 'Services', status: 'FAIL' }] } }, ui, ...extra });
const page = (now, extra = {}) => {
  const view = buildView(inputs(now, extra));
  return { view, html: renderToStaticMarkup(<DashboardPrint view={view} ui={extra.ui || ui} set={set} universe={extra.universe || universe} now={now} />) };
};

describe('pre-open honesty (must-fix 1)', () => {
  it('uses the API last_session close and signed move fields before the first tick', () => {
    const {view, html} = page(ist(D, '08:00:00'), {insight: insightAt(`${D}T06:00:00+05:30`, {
      last: 22811.35, change: 0, percent_change: 0,
      last_session: {date: '2026-10-07', close: 22811.35, previous_close: 22888.95, change: -77.6, change_pct: -0.34},
    })});
    expect(view.indexRows[0]).toMatchObject({last: 22811.35, change: -77.6, percent_change: -0.34, move_label: 'last session · Wed 7 Oct'});
    // T-1086 (live Sat 24 Oct): a Saturday row the market-data service built from Friday (no live Kite read) is labelled
    // with its session day too; the old page labelled only pre-open rows
    const saturday = buildView(inputs(ist('2026-10-24', '12:00:00'), {insight: insightAt('2026-10-23T15:30:00+05:30', {
      source: 'KITE_LAST_SESSION', last: 22600, change: -135.4, percent_change: -0.6, previous_close: 22735.4,
      last_session: {date: '2026-10-23', close: 22600, previous_close: 22735.4, change: -135.4, change_pct: -0.6},
    })}));
    expect(saturday.indexRows[0]).toMatchObject({last: 22600, change: -135.4, move_label: 'last session · Fri 23 Oct'});
    expect(saturday.indexRows[1].move_label).toBeUndefined();   // a row without the label stays as sent
    // T-1399 / T-1402: the price and its move are shown once, in the Market & status panel (tests/shell.test.jsx)
    expect(html).not.toContain('−77.60');
  });
  it('shows a short start-time label before F&O pre-open prices arrive', () => {
    const row = indexRow('NIFTY', { timestamp: `${D}T09:11:30+05:30` });
    expect(gapFor(row, at('08:55:00')).text).toBe('Pre-open prices from about 09:10');
    expect(gapFor(row, at('09:05:00')).text).toBe('Pre-open prices from about 09:10');
    expect(gapFor(indexRow('NIFTY', { timestamp: '2026-10-07T15:30:00+05:30' }), at('09:12:00')).text).toBe('Not available · no pre-open price received yet today');
    const g = gapFor(row, at('09:12:00'));
    expect(g.value).toBeCloseTo((25184.3 / 25079.6 - 1) * 100, 6);
    expect(g.text).toMatch(/^Indicative pre-open ▲ \+0\.417% · as of 09:11:30$/);
  });
  it('labels a fresh indicative pre-open quote as pre-open, not as yesterday’s close', () => {
    const p = at('09:12:00');
    expect(freshness(`${D}T09:11:30+05:30`, ist(D, '09:12:00'), 120, p))
      .toMatchObject({stale: false, closed: false, text: 'pre-open · as of 09:11:30 · 30 s'});
  });
  it('T-1543: a quote stamped 09:08-09:10 is not yet called the pre-open price (random close)', () => {
    // Since 7 Sep 2026 F&O order entry closes at a RANDOM time between 09:08 and 09:10 (NSE/FAOP/74970; NSE
    // Equity Derivatives pre-open page). Before 09:10 the book may still be open, so a quote then is not shown as the
    // discovered pre-open price: the conservative reading keeps it as the previous close and the gap unavailable.
    const p = at('09:09:30');
    expect(p.id).toBe('PREOPEN');
    expect(freshness(`${D}T09:09:00+05:30`, ist(D, '09:09:30'), 120, p)).toMatchObject({closed: true, text: 'as of 09:09:00'});
    expect(freshness(`${D}T09:09:00+05:30`, ist(D, '09:09:30'), 120, p).preopen).toBeUndefined();
    expect(gapFor(indexRow('NIFTY', { timestamp: `${D}T09:09:00+05:30` }), p).text).toBe('Pre-open prices from about 09:10');
    expect(gapFor(indexRow('NIFTY', { timestamp: `${D}T09:09:00+05:30` }), at('09:10:30')).text)
      .toBe('Not available · no pre-open price received yet today');
  });
  it('uses the same-day pre-open quote: the gap KPI keeps a small move and the stocks KPI the quote stamp', () => {
    const ts = `${D}T09:09:30+05:30`;
    const {view} = page(ist(D, '09:10:00'), {insight: insightAt(ts, {last: 22363.8, change: 0.45, previous_close: 22363.35,
      percent_change: 0, high: 22363.8, low: 22363.8})});
    const kpis = dashboardKpis(view);
    expect(view.indexRows[0].timestamp).toBe(ts);
    expect(kpis.find(k => k.id === 'stocks').asOf).toBe(ts);   // its age is the pre-open quote's, not the last close's
    expect(kpis.find(k => k.id === 'stocks').closed).toBe(false);
  });
  it('does not claim a zero-width pre-open tick is a day range', () => {
    const html = renderToStaticMarkup(<IndexToday row={indexRow('NIFTY', {low: 22364.15, high: 22364.15, last: 22364.15})}
      phase={at('09:10:00')} can={false} selected={false} onSelect={() => {}} />);
    expect(text(html)).toMatch(/Low — High —/);   // UI WP-2 (spec H10): the level tiles, unavailable before the open
    const {view} = page(ist(D, '09:10:00'), {insight: insightAt(`${D}T09:09:30+05:30`, {low: 22364.15, high: 22364.15, last: 22364.15})});
    expect(dashboardKpis(view).map(k => k.id)).not.toContain('range');   // T-2507: the range is the index card's bar only
  });
  // T-1402: India VIX before the open (previous close, never a fresh value) is the Market panel's (tests/shell.test.jsx).
  // T-2507 (design 8.2): the "Before you trade" card left; the Opening gap KPI says when pre-open prices arrive
  it('the EARLY page says the gap is not known yet in the KPI, with no pre-open card (readiness is in the app shell)', () => {
    const { view, html } = page(ist(D, '08:55:00'), { insight: insightAt('2026-10-07T15:30:00+05:30') });
    expect(dashboardKpis(view).find(k => k.id === 'gap')).toMatchObject({ label: 'Opening gap', value: null, reason: 'Pre-open prices from about 09:10' });
    const t = text(html);
    expect(t).not.toMatch(/Before you trade|GIFT Nifty|NIFTY futures pre-open/);
    expect(t).not.toMatch(/ban list|Kite logged in/i);   // readiness is owned by the header, not duplicated
    expect(t).not.toMatch(/India VIX/);                   // VIX is the header strip's
  });
});

describe('09:16 on a gap day (must-fix 3)', () => {
  it('index rows carry "from open" and the range bar an open marker', () => {
    const p = at('09:20:00');
    expect(fromOpen(indexRow('NIFTY'), p).pts).toBeCloseTo(94.3, 6);
    expect(fromOpen(indexRow('NIFTY'), at('09:05:00'))).toBeNull();
    const { html } = page(ist(D, '09:20:00'));
    expect(html).toMatch(/data-mark="open"|data-testid="open-marker"/);
    expect(at('09:20:00').id).toBe('SESSION');
    expect(html).not.toContain('data-testid="phase-pill"'); // phase is shown by the shell
  });
  it('T-835 movers "vs open" ranks by the day open once trading opens; UNAVAILABLE without an open or before the open', () => {
    const session = {id: 'SESSION'};
    const m = movers(universe.items, 'open', 6, session);
    expect(m.unavailable).toMatch(/^Not available: no company open yet/);   // these items have no open
    expect(m.rising).toEqual([]);
    const opened = [{...universe.items[0], dayOpen: 98}, {...universe.items[1], dayOpen: 104}, {...universe.items[2], dayOpen: 99}];
    const ranked = movers(opened, 'open', 6, session);
    expect(ranked.unavailable).toBeUndefined();
    expect(ranked.rising.map(r => r.symbol)).toEqual(['BEL', 'INFY']);   // 100 vs 98, 100 vs 99
    expect(ranked.falling.map(r => r.symbol)).toEqual(['LT']);           // 100 vs 104
    expect(movers(opened, 'open', 6, {id: 'PREOPEN'}).unavailable).toMatch(/starts then/);
    expect(movers(universe.items, 'prev').rising.map(r => r.symbol)).toEqual(['BEL', 'LT']);
  });
});

describe('closing auction freeze (must-fix 4)', () => {
  it('15:20 greys the heatmap, movers, breadth and sectors with the auction window', () => {
    const { view, html } = page(ist(D, '15:20:00'), { insight: insightAt(`${D}T15:14:58+05:30`) });
    // T-2507 audit M4: the one closing-auction note (lib/session-phase.ts), the same words as Options
    expect(view.frozen).toBe('Closing auction 15:15–15:35: index and stock prices are frozen, not live. Official close after 15:35. Options trade to 15:40.');
    const t = text(html);
    expect(view.phase.id).toBe('AUCTION');
    // T-1399: the index freeze is said once, by the Market & status panel's session (AUCTION, cash and index frozen)
    expect(t).not.toContain('index frozen 15:15–15:35');
    expect(t).toContain('auction 15:15–15:35');
    expect(html).toContain('data-frozen="true"');
    expect(html).toContain('frozen in the closing auction. Open research.');
  });
  it('13:00 is not frozen', () => {
    expect(page(ist(D, '13:00:00')).view.frozen).toBe('');
  });
});

describe('data age (must-fix 6)', () => {
  it('counts up from the quote timestamp between polls and greys at monitoring.quote_stale_seconds', () => {
    const stamp = `${D}T11:42:07+05:30`;
    const p = at('11:42:45');
    expect(freshness(stamp, ist(D, '11:42:45'), 120, p).text).toBe('as of 11:42:07 · 38 s');
    expect(freshness(stamp, ist(D, '11:44:30'), 120, p)).toMatchObject({ stale: true, text: 'as of 11:42:07 · 2 min · STALE (over 120 s)' });
    expect(freshness(stamp, ist(D, '11:42:45'), null, p)).toMatchObject({ stale: true });
    expect(freshness(null, ist(D, '11:42:45'), 120, p).text).toBe('as of not available (no quote timestamp)');
    expect(ageText(3725)).toBe('1 h 2 min');
  });
  it('after the close values are the session close, not "stale"', () => {
    const f = freshness(`${D}T15:35:00+05:30`, ist(D, '18:00:00'), 120, at('18:00:00'));
    expect(f.stale).toBe(false);
    expect(f.text).toBe('as of 15:35:00');
  });
});

describe('UNAVAILABLE paths', () => {
  // T-1402: open risk at the stops (unreadable, a leg without a stop, the GET /risk-day figure) is the Market panel's risk
  // line (components/shell/market-panel.js; tests/shell.test.jsx and t1394-shell.spec.ts check it).
  it('T-513 (D-02): the Dashboard does not repeat open risk; GET /risk-day stays the one source (read by the shell)', () => {
    const { html } = page(ist(D, '11:00:00'));
    expect(html).not.toMatch(/data-testid="open-risk"|Open risk|loss if every open stop fills/);
  });
  it('breadth shows unavailable; events use plain fallback copy', () => {
    // T-1141: readiness is shown once, in the app shell; the Dashboard no longer repeats it or polls for it
    const html = page(ist(D, '11:00:00')).html;
    expect(html).not.toMatch(/data-testid="readiness"|readinessReserve|System \d+\/\d+/);
    expect(html).not.toContain('Index prices · ');   // T-1399: the index price age is in the header strip
    expect(html).not.toContain('Kite indices');
    expect(breadthView({ data: {} }).main).toBe('Not available');
    expect(eventsView(null, 'timed out')).toEqual({detail: 'timed out', groups: []});
    expect(eventsView({ calendar: { events_today: [] } }).groups).toEqual([{when: 'Today', items: [], empty: 'No market events listed for today'}]);
    expect(eventsView({ calendar: { events_today: [] } }).detail).toContain('not a safety signal');
  });
  it('T-2684: an empty day says why and names the next event; each event shows its source', () => {
    const why = 'no scheduled event today; next: NIFTY weekly options expiry Mon 9 Nov (Kite instrument list)';
    const empty = eventsView({ calendar: { events_today: [], events_reason: why } });
    expect(empty.groups[0].empty).toBe(why);
    expect(empty.detail).toBe(`${why} This is not a safety signal.`);
    const listed = eventsView({ calendar: { events_today: [{ kind: 'EXPIRY', label: 'NIFTY weekly options expiry', symbols: [], source: 'Kite instrument list' }] } });
    const html = renderToStaticMarkup(<EventsBody events={listed} />);
    expect(text(html)).toContain('NIFTY weekly options expiry');
    expect(text(html)).toContain('Kite instrument list');
    const after = eventsView({ calendar: { events_today: [], events_next: { session: '2026-11-06', items: [], reason: 'no scheduled event that session; next: X' } } }, '', { id: 'CLOSED' });
    expect(after.groups.at(-1).empty).toBe('no scheduled event that session; next: X');
  });
  it('the page renders the reasons when the desk and the index feed are down', () => {
    const { view, html } = page(ist(D, '11:00:00'), { monitor: { data: null, error: 'HTTP 503' }, insight: { data: null, error: 'Kite session expired' } });
    const t = text(html);
    const kpis = dashboardKpis(view);
    expect(kpis.find(k => k.id === 'stocks').reason).toContain('Kite session expired');
    expect(html).toContain('data-card="desk"'); // failed read has its own retry, never an invented zero
    expect(t).toContain('Could not read waiting ideas');
    expect(html).not.toContain('data-testid="desk-waiting"');
    expect(t).toContain('Kite session expired');
    expect(html).not.toContain('data-testid="daily-budget"');
  });
});

describe('from the desk', () => {
  // T-2507 (design 8.2): the To approve table (premium vs entry, CHASE / DECIDE) left; the Desk decides, the Dashboard
  // says how many ideas wait, in one line that opens the Desk, and nothing at 0
  it('Trade ideas: only Ready - verified ideas count as ready; watch-only ones are counted apart (owner 6 Nov, T-2953), at 0 "Nothing qualifies right now" linking to what would change it (T-3773), no internal words', () => {
    const row = desk_action => ({ symbol: 'X', desk_action });
    const ready = { ...monitor, counts: { ...monitor.counts, queue: 3 }, queue: { items: [row('TAKE'), row('TAKE'), row('WATCH')] } };
    expect(deskWaiting(ready)).toEqual({ count: 2, watching: 1, asOf: monitor.as_of });
    const html = page(ist(D, '11:42:07'), { monitor: { data: ready, error: '' } }).html;
    expect(html).toMatch(/data-card="desk"[\s\S]*Trade ideas[\s\S]*href="\/ideas">2 ready · verified ›/);
    expect(text(html)).not.toMatch(/CHASE|DECIDE|To approve|Premium now vs entry|Approve\b|Reject\b/);
    const watch = { ...monitor, counts: { ...monitor.counts, queue: 2 }, queue: { items: [row('WATCH'), row('WATCH')] } };
    expect(deskWaiting(watch)).toEqual({ count: 0, watching: 2, asOf: monitor.as_of });
    expect(page(ist(D, '11:42:07'), { monitor: { data: watch, error: '' } }).html).toMatch(/Nothing qualifies right now · 2 on watch · what would change it ›/);
    const none = { ...monitor, counts: { ...monitor.counts, queue: 0 }, queue: { items: [] } };
    expect(page(ist(D, '11:42:07'), { monitor: { data: none, error: '' } }).html).toMatch(/data-card="desk"[\s\S]*href="\/ideas" data-testid="desk-silence-line">Nothing qualifies right now · what would change it ›/);
  });
  it('owner 6 Nov ("Act now but shows nothing"): the Desk card says Act now only when an idea is waiting', () => {
    const view = withPlan('11:00:00').view;
    const desk = count => dashboardCards({ view: { ...view, desk: { count, asOf: monitor.as_of } }, ui, set, universe, cols: 2 }).find(c => c.id === 'desk');
    expect(desk(5)).toMatchObject({ urgency: 'act', calm: false });   // the card reads "Act now"
    expect(desk(0)).toMatchObject({ urgency: 'act', calm: true });    // same place, no "Act now" word (CardGrid)
    // T-3380: on the drawn card grid (it was a regex over CardGrid's source)
    const drawn = card => renderToStaticMarkup(<DrawerProvider><CardGrid label="Cards" cards={[{ ...card, title: 'Desk', body: 'x' }]} /></DrawerProvider>);
    expect(drawn(desk(5))).toMatch(/data-urgency-word="">Act now</);
    expect(drawn(desk(0))).not.toContain('data-urgency-word');
    expect(drawn(desk(0))).toContain('data-urgency="act"');   // same place in the order (act first), no word
  });
});

describe('no chart request before opening; research drawer on demand', () => {
  it('the page polls no chart endpoint and renders no chart or drawer until a company is opened', () => {
    const { html } = page(ist(D, '11:00:00'));
    expect(html).not.toMatch(/<canvas|<svg[^>]*class="[^"]*recharts|company research/);
    const withDrawer = renderToStaticMarkup(<DashboardPrint view={buildView(inputs(ist(D, '11:00:00')))} ui={{ ...ui, research: 'BEL' }} set={set} universe={universe} now={ist(D, '11:00:00')} />);
    expect(withDrawer).toContain('BEL · company research');
  });
  it('no v2 source imports a chart library or a chart endpoint; research is requested only inside the drawer', () => {
    const dir = path.resolve(here, '../components/dashboard');
    for (const file of readdirSync(dir).filter(f => /\.(js|jsx)$/.test(f))) {
      const src = readFileSync(path.join(dir, file), 'utf8');
      expect(src, file).not.toMatch(/lightweight-charts|recharts|chart-data|watch\/chart|ideas\/[^'"`]*\/chart/);
      if (file !== 'ResearchDrawer.jsx') expect(src, file).not.toMatch(/askResearch\(/);
    }
  });
  it('the drawer links to the Live chart page and states research is context only', () => {
    const t = text(renderToStaticMarkup(<DrawerBody symbol="BEL" item={universe.items[0]} indexName="NIFTY 50" now={ist(D, '15:15:09')} research={null} error="" onLocalPc={false} />));
    expect(t).toContain('Open in Live chart');
    expect(t).toContain('Kite · 15:14:59 · 10 s');   // owner 12 Nov 2026: the price tile's source and age line
    expect(t).toContain('does not approve a trade');
    expect(liveChartHref('M&M')).toBe('/charts?symbol=M%26M');
  });
  it('T-2451: the server\'s fixed sentences carry the rule-text label, never the AI label', () => {
    const research = { answer: 'Relevant source evidence is shown below.', answer_source: 'rule_text', results: [] };
    const html = renderToStaticMarkup(<DrawerBody symbol="BEL" item={universe.items[0]} indexName="NIFTY 50" now={ist(D, '15:15:09')} research={research} error="" />);
    expect(html).not.toContain('data-ai-label');
    expect(text(html)).toContain('MarketMind rule text');
    // an answer without a source field is not assumed to be AI either
    const bare = renderToStaticMarkup(<DrawerBody symbol="BEL" item={universe.items[0]} indexName="NIFTY 50" now={ist(D, '15:15:09')} research={{ answer: 'x', results: [] }} error="" />);
    expect(bare).not.toContain('data-ai-label');
  });
  it('T-2451: a model answer keeps the AI label with its provider', () => {
    const research = { answer: 'BEL reported an order.', answer_source: 'model', model: 'qwen3:8b', local: true, results: [] };
    const html = renderToStaticMarkup(<DrawerBody symbol="BEL" item={universe.items[0]} indexName="NIFTY 50" now={ist(D, '15:15:09')} research={research} error="" />);
    expect(html).toContain('data-ai-label="on"');
    expect(text(html)).toContain('AI · qwen3:8b · local');
    expect(text(html)).not.toContain('MarketMind rule text');
  });
});

describe('one canonical dashboard', () => {
  it('mounts the dashboard directly, regardless of retired query and storage choices', () => {
    const source = readFileSync(path.resolve(here, '../app/home/page.jsx'), 'utf8');
    expect(source).toContain('<Dashboard config={config} />');
    expect(source).not.toMatch(/DashSwitch|pickDashMode/);
  });
  it('does not offer a link to the retired layout', () => {
    const {html} = page(ist(D, '11:00:00'));
    expect(html).not.toContain('?dash=v1');
  });
});

// T-2507 (design 8.2, owner 31 Oct; old code: the heatmap was the second card on a 3- or 4-column grid, before NIFTY 50
// today): the cards read in urgency order on every grid and in every phase: act now (Trade ideas), then watch
// (NIFTY 50 today, Bank NIFTY today, Events), then info (Sectors, Biggest moves, Heatmap, the phase card).
// T-1765 keeps the heatmap wide beside one-column cards on the grids layout.json lists.
describe('T-2507 Dashboard cards in urgency order (act now, watch, info)', () => {
  const ACT = ['desk'], WATCH = ['every-index', 'events', 'provisional'], INFO = ['phase', 'now'];   // T-3759: the Now card is an info card
  const level = id => (ACT.includes(id) ? 0 : WATCH.includes(id) ? 1 : INFO.includes(id) ? 2 : 3);
  it('puts every watch card before every info card on every grid and phase; the index cards are not grid cards', () => {
    const view = buildView(inputs(ist(D, '11:00:00')));
    expect(view.desk.count + view.desk.watching, 'the fixture has ideas in the Desk queue').toBeGreaterThan(0);
    for (const cols of [null, 1, 2, 3, 4]) for (const pagePhase of ['preopen', 'session', 'closed']) {
      const ids = dashboardCards({view, ui, set, universe, cols, pagePhase}).map(c => c.id);
      const at = `cols ${cols}, ${pagePhase}`;
      expect(ids.every(id => level(id) < 3), `${at}: ${ids}`).toBe(true);
      expect(ids.map(level), `${at}: ${ids}`).toEqual([...ids.map(level)].sort((a, b) => a - b));
      expect(ids[0], at).toBe('desk');
      for (const id of INDEX_BLOCK) expect(ids, `${at}: ${id} is in the index block`).not.toContain(id);
    }
  });
  // T-3759: the Now card is one of the page's cards, titled by the stage of the session the served phase gives
  it('T-3759: the Now card follows the session: a stage title, one row per question', () => {
    const view = buildView(inputs(ist(D, '11:00:00')));
    const card = dashboardCards({view, ui, set, universe, pagePhase: 'session'}).find(c => c.id === 'now');
    expect(card?.title).toMatch(/^Now · (The open|The first hour|Midday|The last hour)$/);
    expect(renderToStaticMarkup(<main>{card.body}</main>)).toContain('data-testid="now-strip"');
  });
  // T-3799 (owner 17 Nov 2026: "select the index at top then scroll to the bottom to see the heatmap"): the chosen
  // index's day, moves, sectors and heatmap sit together in the index block with the switcher, before the grid
  it('T-3799: the index block holds the chosen index\'s day, moves and heatmap, titled with its plain name', () => {
    const view = buildView(inputs(ist(D, '11:00:00'), {ui: {...ui, index: 'BANKNIFTY'}}));
    const cards = indexBlockCards({view, ui: {...ui, index: 'BANKNIFTY'}, set, universe});
    expect(cards.map(c => c.id).filter(id => id !== 'sectors')).toEqual(['index-today', 'moves', 'heat', 'events']);   // T-3799: Events moved up beside the sectors
    expect(cards[0].title).toBe('Bank NIFTY today');   // plain words, never the feed name "NIFTY BANK"
    expect(buildView(inputs(ist(D, '11:00:00'))).chosen.symbol).toBe('NIFTY');
  });
  it('T-3663 / T-3799: the heatmap is never a sized grid card', () => {
    const view = buildView(inputs(ist(D, '11:00:00')));
    expect(dashboardCards({view, ui, set, universe}).find(c => c.id === 'heat')).toBeUndefined();
    expect(indexBlockCards({view, ui, set, universe}).find(c => c.id === 'heat').w).toBeUndefined();
    expect(LAYOUT.dashboardHeat.byCols).toBeUndefined();
  });
});

describe('teaching and phone', () => {
  it("every KPI has its why (help) and the Glossary explains the page terms", () => {
    const { view, html } = page(ist(D, '11:00:00'));
    expect((html.match(/aria-label="Why: /g) || []).length).toBeGreaterThanOrEqual(6);
    expect(dashboardKpis(view).every(k => k.help)).toBe(true);
    expect(html).not.toContain('<b>Learn</b>');
    expect(html).toContain('Glossary');   // the heatmap card's Glossary button opens the drawer
    const glossary = text(renderToStaticMarkup(<GlossaryBody />));
    for (const term of ['Stocks up / down', 'Previous close', 'Opening gap', 'Day range', 'Frozen (closing auction)']) expect(glossary).toContain(term);
    expect(glossary).not.toMatch(/max pain|PCR|OI build|CHASE|India VIX/i);
  });
  it('phone: section buttons Index / Heatmap / Events jump to the stacked cards (T-3799: the index block first)', () => {
    const html = renderToStaticMarkup(<DashboardView view={buildView(inputs(ist(D, '11:00:00')))} ui={ui} set={set} universe={universe} now={ist(D, '11:00:00')} />);
    expect(html).toMatch(/aria-label="Home sections"/);
    expect(text(html)).toMatch(/Index Heatmap Events/);
  });
  it('T-2173 phone: no swipe hint (the KPI tiles wrap, nothing scrolls sideways)', () => {
    const html = renderToStaticMarkup(<DashboardView view={buildView(inputs(ist(D, '11:00:00')))} ui={ui} set={set} universe={universe} now={ist(D, '11:00:00')} />);
    expect(html).not.toMatch(/dashboard-kpi-swipe-hint|Swipe for more/);
  });
  it('T-3660: index names come from the one index list (lib/indices.js)', () => {
    expect(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'SENSEX50'].map(s => indexName({ symbol: s })))
      .toEqual(['NIFTY 50', 'Bank NIFTY', 'Fin NIFTY', 'SENSEX 50']);
  });
});



describe('plain dashboard toolbar and session wording', () => {
  it('repeats no session, close or price age (T-1399: the Market & status panel has them) and offers the Glossary', () => {
    const {html} = page(ist(D, '20:00:00'));
    expect((text(html).match(/index close 15:35/g) || []).length).toBeLessThanOrEqual(1);
    expect(html).not.toContain('data-testid="phase-pill"');
    expect(html).not.toContain('data-testid="kite-age"');
    expect(html).not.toContain('data-kpi="vix"');
    expect(text(html)).toContain('Glossary');
    expect(text(html)).not.toMatch(/Learn OFF|Tour|\b[DT]-\d{3}\b/);
  });
  it('explains every why and glossary entry without internal IDs', () => {
    for (const value of [...Object.values(DASHBOARD_KPI_HELP), ...glossaryFor('dashboard').flatMap(g => [g.term, g.text])]) expect(value).not.toMatch(/\b[DT]-\d{3}\b/);
  });
});

// ── T-2507 (owner 31 Oct; design docs/designs/T-2507-one-job-per-page.md 8.2, 8.6): one job per page. The Dashboard
// answers "how is the market moving, and what is the plan?". Old code: KPIs NIFTY range today / My day, net / Gap at the
// open (percent); cards Breadth, Option chain · all indices, Levels to watch, Market news, To approve, Before you trade,
// a ten-section Morning brief and an Evening recap of idea outcomes. SIMULATED payloads, fixed clock.
const planBody = (extra = {}) => ({
  as_of: `${D}T09:00:00+05:30`,
  backdrop: { indices: { NIFTY: { pdh: 25150, pdl: 24980 }, BANKNIFTY: { pdh: 56600, pdl: 56200 } } },
  calendar: { events_today: [{ kind: 'RBI_POLICY', label: 'RBI policy decision', symbols: [] }] },
  morning_brief: { bias: { value: 'TREND_UP', as_of: `${D}T09:00:00+05:30`, stale: false },
    yesterday: { total_r: 1.5, wins: 2, losses: 1, as_of: `${D}T08:00:00+05:30` } },
  evening_recap: { visible: false, session: D, ideas: 4, hits: 2, stops: 1, total_r: 1.25 },
  ...extra,
});
const withPlan = (hms, extra = {}, day = D) => page(ist(day, hms), { plan: { data: planBody(extra), error: '' } });

describe('T-2507 the Dashboard KPI strip (design 8.2)', () => {
  it('six tiles in the design order, one short label each', () => {
    const kpis = dashboardKpis(withPlan('11:00:00').view);
    expect(kpis.map(k => k.label)).toEqual(['Opening gap', 'Market trend', 'Stocks up / down', 'Sectors up', 'Next event', 'News on your trades']);
  });
  it('Opening gap: points after the open, the pre-open price before it, "Closed until" on a weekend', () => {
    const gap = id => dashboardKpis(id).find(k => k.id === 'gap');
    // open 25,090 vs previous close 25,079.6
    expect(gap(withPlan('11:00:00').view)).toMatchObject({ value: '+10', unit: 'pts', change: '▲ +0.04%' });
    const pre = gap(page(ist(D, '09:12:00'), { insight: insightAt(`${D}T09:11:30+05:30`) }).view);
    expect(pre).toMatchObject({ value: '+105', unit: 'pts' });
    expect(pre.change).toMatch(/^pre-open price vs close · ▲ \+0\.42%$/);
    const sat = page(ist('2026-10-17', '10:00:00'), { insight: insightAt('2026-10-16T15:30:00+05:30') }).view;
    expect(gap(sat)).toMatchObject({ label: 'Closed until', value: 'Mon 19 Oct 09:15' });
  });
  it('Market trend is the plan\'s bias in words, said once on the page', () => {
    const { view, html } = withPlan('11:00:00');
    expect(dashboardKpis(view).find(k => k.id === 'trend').value).toBe('Trend up');
    expect(text(html).match(/Trend up/g) || []).toHaveLength(1);   // KPI only: the plan card no longer repeats the bias
  });
  it('Next event: today\'s while the session runs, the next session\'s after the close', () => {
    expect(dashboardKpis(withPlan('11:00:00').view).find(k => k.id === 'event')).toMatchObject({ value: 'RBI policy decision', change: 'Today' });
    const after = withPlan('18:00:00', { calendar: { events_today: [], events_next: { session: '2026-10-09', items: [{ label: 'TCS results', symbols: ['TCS'] }] } } });
    expect(dashboardKpis(after.view).find(k => k.id === 'event')).toMatchObject({ value: 'TCS results (TCS)', change: 'Next session · Fri 9 Oct' });
  });
  it('News on your trades counts the stories naming the trader\'s symbols and opens the News page', () => {
    const news = { data: { fetchedAt: `${D}T11:40:00+05:30`, items: [{ id: 1, title: 'x', tickers: ['RELIANCE'] }, { id: 2, title: 'y', tickers: ['ITC'] }] }, error: '' };
    const mine = { ...monitor, active: [], queue: { items: [{ event_id: 'r1', symbol: 'RELIANCE' }] } };
    const view = buildView(inputs(ist(D, '11:00:00'), { news, monitor: { data: mine, error: '' } }));
    expect(dashboardKpis(view).find(k => k.id === 'news')).toMatchObject({ value: '1', unit: 'story', change: 'RELIANCE · 0 on open trades, 1 on trade ideas' });
    const html = renderToStaticMarkup(<DashboardView view={view} ui={ui} set={set} universe={universe} now={ist(D, '11:00:00')} />);
    expect(html).not.toMatch(/data-testid="dash-news"|Market news/);
  });
});

describe('T-2507 the Dashboard cards (design 8.2)', () => {
  it('the deleted cards stay deleted: breadth, option chain, levels to watch, market news, to approve, before you trade', () => {
    for (const hms of ['08:55:00', '11:00:00', '18:00:00']) {
      const { html } = withPlan(hms);
      expect(html).not.toMatch(/data-card="(breadth|oichain|plan|news|approve|pre|brief|recap)"/);
      expect(text(html)).not.toMatch(/Option chain|Levels to watch|Market news|To approve|Before you trade|PCR/);
      if (hms !== '08:55:00') expect(text(html)).not.toMatch(/max pain/i);   // T-2861: before the open, the brief's line only
    }
  });
  it('urgency order: Trade ideas, then the watch cards (indices, events), then the information cards', () => {
    const view = withPlan('11:00:00').view;
    const ids = dashboardCards({ view, ui, set, universe, cols: 2 }).map(c => c.id);
    expect(ids).toEqual(['desk', 'every-index', 'events', 'provisional', 'now', 'phase']);   // T-3759: the Now card, an info card, before the phase card
    // T-3799: the chosen index's cards lead the page in the index block (sectors only with more than one sector)
    expect(indexBlockCards({ view, ui, set, universe }).map(c => c.id)).toEqual(['index-today', 'moves', 'sectors', 'heat', 'events']);
  });
  it('the index cards mark yesterday\'s high and low and today\'s open on the range bar', () => {
    const { html } = withPlan('11:00:00');
    const n50 = html.slice(html.indexOf('data-card="index-today"'), html.indexOf('data-card="moves"'));
    expect(n50).toContain('NIFTY 50 today');
    expect(n50).toContain('data-testid="yesterday-high"');
    expect(n50).toContain('data-testid="yesterday-low"');
    expect(n50).toContain('data-testid="open-marker"');
    expect(n50).toMatch(/aria-label="Today 25,061\.00 to 25,201\.00, open 25,090\.00, yesterday 24,980\.00 to 25,150\.00/);
    expect(text(n50)).not.toMatch(/Close 25,184/);   // the off-market "Close ..." line left: the header strip shows prices
  });
  it('Events: today in session; today and the next session after the close; Monday on a weekend', () => {
    const groups = (hms, day = D, extra = {}) => buildView(inputs(ist(day, hms), { plan: { data: planBody(extra), error: '' } })).events.groups.map(g => g.when);
    expect(groups('11:00:00')).toEqual(['Today']);
    expect(groups('18:00:00')).toEqual(['Today', 'Next session · Fri 9 Oct']);
    expect(groups('10:00:00', '2026-10-17')).toEqual(['Next session · Mon 19 Oct']);
    const unserved = eventsView(planBody(), '', phaseAt(config, ist('2026-10-17', '10:00:00')), '2026-10-19').groups[0];
    expect(unserved).toMatchObject({ items: [], empty: 'Not available · the plan lists today\'s events only' });
  });
});

describe('T-2507 the phase card (design 8.2 / 8.6)', () => {
  const plan = planBody();
  it('before the open: Morning brief with the trend and yesterday\'s result (no calendar, sectors, movers, PCR, VIX)', () => {
    expect(phaseCardView(at('08:55:00'), plan)).toMatchObject({ title: 'Morning brief', lines: ['Market trend: Trend up.', "Yesterday's ideas made +1.50 R in total; 2 reached their first target and 1 hit their stop first."] });
    const t = text(withPlan('08:55:00').html);
    expect(t).not.toMatch(/Key levels|Today’s calendar|Top movers|India VIX|PCR|F&O ban list/);
  });
  // T-2860 / T-2861 (live 5 Nov 09:07: "Market trend: Trend up" was a KPI tile outside the brief, the brief had two lines
  // and no OI wall, max pain or previous close): before 09:15 the trend is the brief's line only and the brief names the
  // previous session's close for each level
  it('before the open: the brief carries the trend, previous close, OI walls and max pain with the close they are of', () => {
    const pre = planBody({
      backdrop: { indices: { NIFTY: { pdh: 25150, pdl: 24980, pdc: 23960.6, levels_session: '2026-10-07', pdc_source: 'KITE_CLOSED' } } },
      morning_brief: { ...planBody().morning_brief, levels: { option_interest: [
        { label: 'OI resistance', value: 25000, text: '25,000', source: 'KITE_CLOSED', as_of: '2026-10-07T15:40:01+05:30' },
        { label: 'OI support', value: 24000, text: '24,000', source: 'KITE_CLOSED', as_of: '2026-10-07T15:40:01+05:30' },
        { label: 'max pain', value: 24400, text: '24,400', source: 'KITE_CLOSED', as_of: '2026-10-07T15:40:01+05:30' }] } },
    });
    const v = phaseCardView(at('09:07:00'), pre);
    expect(v.lines.slice(0, 4)).toEqual(['Market trend: Trend up.', 'NIFTY previous close 23,960.6 (close of 7 Oct)',
      'NIFTY OI walls: resistance 25,000 · support 24,000 (close of 7 Oct)', 'NIFTY max pain 24,400 (close of 7 Oct)']);
    const { view, html } = page(ist(D, '09:07:00'), { plan: { data: pre, error: '' } });
    expect(dashboardKpis(view).map(k => k.id)).not.toContain('trend');   // old: a "Market trend" KPI tile before the open
    expect(text(html).match(/Trend up/g) || []).toHaveLength(1);         // said once: the brief's line
    expect(html).toContain('id="morning-brief"');
    // T-2861 (live 12 Nov 09:03): CLOSED OI rows read before today's open carry today's read time; the line names the
    // levels session's close, not today (old: "close of 8 Oct")
    const readToday = '2026-10-08T09:03:00+05:30';
    const early = planBody({ ...pre, morning_brief: { ...pre.morning_brief, levels: { option_interest:
      pre.morning_brief.levels.option_interest.map(r => ({ ...r, as_of: readToday })) } } });
    expect(phaseCardView(at('09:07:00'), early).lines.slice(2, 4)).toEqual([
      'NIFTY OI walls: resistance 25,000 · support 24,000 (close of 7 Oct)', 'NIFTY max pain 24,400 (close of 7 Oct)']);
    // in the session the trend is the KPI tile again
    const live = withPlan('11:00:00');
    expect(dashboardKpis(live.view).map(k => k.id)).toContain('trend');
  });
  it('in the session: Yesterday\'s result, one line', () => {
    expect(phaseCardView(at('11:00:00'), plan)).toMatchObject({ title: 'Yesterday\'s result', lines: ["Yesterday's ideas made +1.50 R in total; 2 reached their first target and 1 hit their stop first."] });
  });
  it('after the close: Evening recap, market only, with Ideas today and Add evening notes (no Ideas / Hits / Stops / Total R)', () => {
    const v = phaseCardView(at('18:00:00'), { ...plan, evening_recap: { ...plan.evening_recap, visible: true } });
    expect(v.title).toBe('Evening recap');
    expect(v.links.map(l => [l.text, l.href])).toEqual([['Ideas today ›', '/ideas?review=today'],
      ['Add evening notes ›', '/trades?tab=history#evening-notes']]);
    const t = text(withPlan('18:00:00', { evening_recap: { ...plan.evening_recap, visible: true } }).html);
    expect(t).not.toMatch(/\bHits\b|\bStops\b|Total R|Biggest mover|\+1\.25 R/);
  });
  it('weekend: the last session, this week\'s result and the evening notes as links', () => {
    const v = phaseCardView(phaseAt(config, ist('2026-10-17', '10:00:00')), plan);
    expect(v).toMatchObject({ title: 'Last session', lines: ['Last session: Fri 16 Oct'] });
    expect(v.links.map(l => l.href)).toEqual(['/ideas?review=today', '/trades', '/trades?tab=history#evening-notes']);
  });
});

// T-2555 (owner 1 Nov, after the revert of the first attempt: Trade ideas joined AHEAD of the drawn cards when its
// read answered, a 0.40 shift): while the monitor, plan and company reads are pending the page draws its fixed watch list
// in its final order, Trade ideas included, each with a loading body in its final box; the info cards (sectors,
// moves, heatmap, phase card) come last and join once their reads answered.
// Old code: the page drew no card until every read had answered (cardsPending -> []), and the desk card was missing at 0.
describe('T-2555 the Dashboard fixed cards while its reads are pending', () => {
  const WAIT = { data: null, error: '' };
  it('draws desk, Every index and Events in their final order, each with a loading state; the index day card too', () => {
    const view = buildView(inputs(ist(D, '11:42:07'), { monitor: WAIT, plan: WAIT, insight: WAIT }));
    expect(view.cardsPending).toBe(true);
    const pending = dashboardCards({ view, ui, set, universe, pending: true });
    expect(pending.map(c => c.id)).toEqual(['desk', 'every-index', 'events']);
    for (const c of pending) expect(renderToStaticMarkup(<>{c.body}</>), c.id).toMatch(/role="status"|aria-busy/);
    expect(renderToStaticMarkup(<>{indexBlockCards({ view, ui, set, universe })[0].body}</>)).toMatch(/role="status"|aria-busy/);
    // the answered page keeps the same first three in the same order, then the info cards
    const done = dashboardCards({ view: buildView(inputs(ist(D, '11:42:07'))), ui, set, universe });
    expect(done.map(c => c.id).slice(0, 3)).toEqual(['desk', 'every-index', 'events']);
  });
  it('the live page draws the pending cards one frame after it mounts (never in the placeholder frame)', () => {
    const view = buildView(inputs(ist(D, '11:42:07'), { monitor: WAIT, plan: WAIT }));
    const first = renderToStaticMarkup(<DashboardView view={view} ui={ui} set={set} universe={universe} now={ist(D, '11:42:07')} drawPending={false} />);
    expect(first).not.toContain('data-card=');
  });
});

describe('T-3167: ideas held to the next open on the phase card', () => {
  it('sums the held ideas in one line under the GIFT NIFTY line, and nothing when none is held', () => {
    const phase = {id: 'PREOPEN', date: '2026-11-10'};
    const plan = {held_overnight: {rows: [{line: 'NIFTY 24500 CE, held to the open: GIFT NIFTY points to an open about +0.6%, with this idea', gap_side: 'with'}]}};
    const gift = {status: 'OK', line: 'GIFT NIFTY implies open ~+0.6%'};   // no estimate fields: the served words
    const lines = phaseCardView(phase, plan, gift).lines;
    expect(lines[0]).toBe(gift.line);
    expect(lines[1]).toBe('Held overnight 1: 1 with the GIFT NIFTY open · NIFTY 24500 CE');
    expect(phaseCardView(phase, {held_overnight: {rows: []}}, gift).lines.some(l => String(l).startsWith('Held overnight'))).toBe(false);
  });

  it('owner 10 Nov: forty held ideas are one line, not a page (old code printed a sentence per idea)', () => {
    const row = (name, side) => ({line: `${name}, held to 2026-11-12: GIFT NIFTY points to an open about +0.5%, with this idea`, gap_side: side});
    const rows = [...Array.from({length: 30}, (_, i) => row(`S${i % 10} 100 CE`, 'with')), ...Array.from({length: 10}, () => row('PE1 200 PE', 'against'))];
    const view = phaseCardView({id: 'HOLIDAY', last: '2026-11-09'}, {held_overnight: {rows}}, null);
    const held = view.lines.filter(l => String(l).includes('Held overnight') || String(l).includes('held to'));
    expect(held).toEqual(['Held overnight 40 ideas on 11 contracts: 30 with the GIFT NIFTY open, 10 against · S0 100 CE, S1 100 CE, S2 100 CE, S3 100 CE, S4 100 CE, S5 100 CE +5 more']);
  });
});
