import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { parseYamlSubset, phaseAt, phaseLabel, dayStatus } from '../components/dashboard-v2/schedule.js';
import {
  dailyBudgetView, deskSummary, freshness, gapFor, movers, premiumFacts, readinessLine, vixView, yourDayView, criticalAlerts,
  breadthView, fromOpen, indexName, eventsView, ageText,
} from '../components/dashboard-v2/model.js';
import { sectionValue } from '../components/dashboard-v2/server-config.js';
import { pickDashMode, queryChoice } from '../components/dashboard-v2/switch.js';
import { readLearn, writeLearn } from '../components/dashboard-v2/teaching.js';
import { POLL_PATHS } from '../components/dashboard-v2/useDashV2.js';
import { buildView, DashboardView } from '../components/dashboard-v2/DashboardV2.jsx';
import DashSwitch from '../components/dashboard-v2/DashSwitch.jsx';
import { DrawerBody, liveChartHref } from '../components/dashboard-v2/ResearchDrawer.jsx';
import LiveValue, {nextTick} from '../components/dashboard-v2/LiveValue.jsx';
import {dashboardPollIntervals, startPolling} from '../components/dashboard/useDashboardData.js';
import {HeatBand, IndexTile, MarketLine, TopBar} from '../components/dashboard-v2/parts.jsx';

// T-395 Dashboard v2. Config fixtures are MIA's REAL config files (schedule, calendar, risk.yaml, ideas.yaml), so a
// schedule change moves these phases with it. Market payloads below are SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const CONFIG = path.resolve(here, '../../../../config');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const schedule = parseYamlSubset(readFileSync(path.join(CONFIG, 'session_schedule.yaml'), 'utf8'));
const calendar = JSON.parse(readFileSync(path.join(CONFIG, 'market_calendar.json'), 'utf8'));
const riskText = readFileSync(path.join(CONFIG, 'risk.yaml'), 'utf8');
const config = {
  schedule, calendar, staleSeconds: sectionValue(readFileSync(path.join(CONFIG, 'ideas.yaml'), 'utf8'), 'monitoring', 'quote_stale_seconds'),
  rules: { openingMinutes: sectionValue(riskText, 'session_rules', 'opening_session_no_trade_minutes'), lastEntry: sectionValue(riskText, 'entry', 'last_new_entry_time_ist') },
};
const ist = (day, hms) => Date.parse(`${day}T${hms}+05:30`);
const D = '2026-10-08';   // a Thursday trading day in the CAS era
const at = hms => phaseAt(config, ist(D, hms));

describe('schedule and config are read, not hard-coded', () => {
  it('parses the real session_schedule.yaml (eras, CAS auction, FO pre-open)', () => {
    expect(schedule.eras.map(e => e.id)).toEqual(['NSE-PRE-CAS', 'NSE-CAS-2026-08']);
    const cas = schedule.eras[1].segments;
    expect(cas.CM_CAS.auction).toEqual(['15:15', '15:35']);
    expect(cas.FO.preopen).toEqual(['09:00', '09:08']);
    expect(cas.INDEX.official_close_known_at).toBe('15:35');
    expect(schedule.eras[1].sources.length).toBeGreaterThan(0);
  });
  it('reads the labelled limits from risk.yaml and ideas.yaml', () => {
    // T-874: the owner's opening window is removed; the last entry is the sourced anchor (resolved by the schedule)
    expect(config.rules).toEqual({ openingMinutes: null, lastEntry: 'INDEX.close' });
    expect(config.staleSeconds).toBe(120);
  });
  it('moves with the schedule: a shifted auction window moves the freeze', () => {
    const shifted = structuredClone(schedule);
    shifted.eras[1].segments.CM_CAS.auction = ['15:00', '15:20'];
    expect(phaseAt({ ...config, schedule: shifted }, ist(D, '15:05:00')).id).toBe('AUCTION');
    expect(at('15:05:00').id).toBe('SESSION');
  });
  it('has no session-time literal in the v2 component code', () => {
    const dir = path.resolve(here, '../components/dashboard-v2');
    for (const file of readdirSync(dir).filter(f => /\.(js|jsx)$/.test(f))) {
      const src = readFileSync(path.join(dir, file), 'utf8');
      expect(src, file).not.toMatch(/['"`](09:0[08]|09:15|09:30|14:45|15:1[05]|15:2[05]|15:3[05]|15:40)['"`]/);
      expect(src, file).not.toMatch(/\b(555|930|915|945)\b(?![-\w])/);
    }
  });
});

describe('Dashboard live feel', () => {
  it('does not mark the private remote owner view read-only', () => {
    const markup = renderToStaticMarkup(<TopBar phaseText="CLOSED" phaseTone="info" kiteAge={{ stale: false, closed: true, text: 'closed' }}
      learn={false} onLearn={noop} onTour={noop} onGlossary={noop} readiness={null} />);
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
  it('runs index and heatmap polling at their session cadence, and slows both after close', () => {
    vi.useFakeTimers();
    try {
      const indices = vi.fn(), heatmap = vi.fn();
      const session = dashboardPollIntervals('SESSION');
      const stopIndex = startPolling(indices, session.indices), stopHeatmap = startPolling(heatmap, session.companies);
      vi.advanceTimersByTime(15_000);
      expect(indices).toHaveBeenCalledTimes(3);
      expect(heatmap).toHaveBeenCalledTimes(1);
      stopIndex(); stopHeatmap();

      const closedIndex = vi.fn(), closedHeatmap = vi.fn();
      const closed = dashboardPollIntervals('CLOSED');
      const stopClosedIndex = startPolling(closedIndex, closed.indices), stopClosedHeatmap = startPolling(closedHeatmap, closed.companies);
      vi.advanceTimersByTime(60_000);
      expect(closedIndex).toHaveBeenCalledTimes(1);
      expect(closedHeatmap).toHaveBeenCalledTimes(1);
      stopClosedIndex(); stopClosedHeatmap();
    } finally { vi.useRealTimers(); }
  });
  it('keeps the final panel shape while the first index and company responses load', () => {
    const market = renderToStaticMarkup(<MarketLine rows={[]} loading kpis={[]} breadth={{}} phase={{}} fresh={{text: ''}} frozen=""
      selected="" selectable={new Set()} onSelect={noop} rowAge={() => ''} why="" onWhy={noop} />);
    const heat = renderToStaticMarkup(<HeatBand universe={{name: 'NIFTY 50', items: [], status: 'LOADING'}} groups={[]}
      mode="sector" onMode={noop} choices={[]} more={[]} selected="NSE:NIFTY 50" onSelect={noop} onOpen={noop}
      frozen="" fresh={{text: ''}} learn={false} />);
    expect(market).toContain('aria-label="Loading indices"');
    expect((market.match(/idxTileSkeleton/g) || []).length).toBeGreaterThan(1);
    expect(heat).toContain('aria-label="Loading companies"');
    expect((heat.match(/heatSkeletonTile/g) || []).length).toBe(18);
  });
});

describe('phase states', () => {
  it('EARLY before the pre-open, PREOPEN, OPENING, SESSION, AUCTION, POSTAUCTION, CLOSED', () => {
    expect(at('08:55:00').id).toBe('EARLY');
    expect(at('09:05:00').id).toBe('PREOPEN');
    expect(at('09:16:00').id).toBe('SESSION');   // T-874: no OPENING phase (no opening no-trade window)
    expect(at('13:00:00').id).toBe('SESSION');
    expect(at('15:20:00').id).toBe('AUCTION');
    expect(at('15:37:00').id).toBe('POSTAUCTION');
    expect(at('16:00:00').id).toBe('CLOSED');
  });
  it('labels every boundary from the schedule and risk.yaml', () => {
    expect(phaseLabel(at('08:55:00'))).toBe('EARLY · pre-open from 09:00 · opens 09:15');
    expect(phaseLabel(at('09:05:00'))).toContain('pre-open prices from about 09:08');
    expect(phaseLabel(at('09:16:00'))).toBe('IN SESSION · entries to 15:15 · F&O to 15:40');   // T-874
    expect(phaseLabel(at('13:00:00'))).toBe('IN SESSION · entries to 15:15 · F&O to 15:40');
    expect(phaseLabel(at('15:20:00'))).toBe('CLOSING AUCTION 15:15–15:35 · options trade to 15:40 · spot frozen');
    expect(phaseLabel(at('16:00:00'))).toBe('CLOSED · session of Thu 08 Oct · index close 15:35 · F&O 15:40');
  });
  it('holiday and weekend name the next session from market_calendar.json (20 Oct holiday -> Wed 21 Oct)', () => {
    const hol = phaseAt(config, ist('2026-10-20', '10:00:00'));
    expect(hol.id).toBe('HOLIDAY');
    expect(phaseLabel(hol)).toBe('HOLIDAY · next session Wed 21 Oct');
    const sat = phaseAt(config, ist('2026-10-17', '10:00:00'));
    expect(sat.id).toBe('WEEKEND');
    expect(sat.next).toBe('2026-10-19');
  });
  it('fails closed: an unverified year, a missing schedule or a missing opening rule', () => {
    expect(phaseAt(config, ist('2027-01-05', '10:00:00')).id).toBe('UNVERIFIED');
    const none = phaseAt({ ...config, schedule: null }, ist(D, '10:00:00'));
    expect(none.id).toBe('UNVERIFIED');
    expect(phaseLabel(none)).toContain('session schedule unreadable');
    expect(dayStatus(schedule, calendar, '2026-11-08').state).toBe('WEEKEND');   // a Sunday, pending Muhurat timings
    const noRule = phaseAt({ ...config, rules: { openingMinutes: null, lastEntry: null } }, ist(D, '09:16:00'));
    expect(noRule.id).toBe('SESSION');
    expect(phaseLabel(noRule)).toContain('entry cut-off UNAVAILABLE');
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
  closed_today: { day: { trades: 2, closed_net: -331.96, unrealised: 356.75, open_legs: 1 }, items: [{net_today: -331.96, net_today_basis: 'gross − charges'}] },
};
const ui = { selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', moversSide: 'up', learn: false, why: '', tour: 0, glossary: false, phoneTab: 'idx', research: '' };
const noop = () => {};
const set = { selected: noop, heatMode: noop, moversBasis: noop, moversSide: noop, toggleLearn: noop, why: noop, tour: noop, glossary: noop, phoneTab: noop, research: noop };
const inputs = (now, extra = {}) => ({ config, now, insight: insightAt(`${D}T11:42:07+05:30`), universe, catalogue: { rows: [] },
  monitor: { data: monitor, error: '' }, acks: { data: { acks: [{ key: 'a2', acked: true }] }, error: '' }, risk: { data: null, error: 'HTTP 503' },
  plan: { data: null, error: '' }, today: { data: { checks: [{ name: 'Zerodha session', status: 'PASS' }, { name: 'Services', status: 'FAIL' }] } }, ui, ...extra });
const page = (now, extra = {}) => {
  const view = buildView(inputs(now, extra));
  return { view, html: renderToStaticMarkup(<DashboardView view={view} ui={extra.ui || ui} set={set} universe={extra.universe || universe} now={now} />) };
};

describe('pre-open honesty (must-fix 1)', () => {
  it('gap is UNAVAILABLE before the F&O pre-open ends and until a pre-open price with today\'s time arrives', () => {
    const row = indexRow('NIFTY', { timestamp: `${D}T09:09:30+05:30` });
    expect(gapFor(row, at('08:55:00')).text).toBe('UNAVAILABLE · pre-open prices from about 09:08');
    expect(gapFor(row, at('09:05:00')).text).toBe('UNAVAILABLE · pre-open prices from about 09:08');
    expect(gapFor(indexRow('NIFTY', { timestamp: '2026-10-07T15:30:00+05:30' }), at('09:10:00')).text).toBe('UNAVAILABLE · no pre-open price received yet today');
    const g = gapFor(row, at('09:10:00'));
    expect(g.value).toBeCloseTo((25184.3 / 25079.6 - 1) * 100, 6);
    expect(g.text).toMatch(/^Indicative pre-open ▲ \+0\.417% · as of 09:09:30$/);
  });
  it('labels a fresh indicative pre-open quote as pre-open, not as yesterday’s close', () => {
    const p = at('09:10:00');
    expect(freshness(`${D}T09:09:30+05:30`, ist(D, '09:10:00'), 120, p))
      .toMatchObject({stale: false, closed: false, text: 'pre-open · as of 09:09:30 · 30 s'});
  });
  it('uses the same-day pre-open quote context and preserves the small index move in the KPI', () => {
    const ts = `${D}T09:09:30+05:30`;
    const {view} = page(ist(D, '09:10:00'), {insight: insightAt(ts, {last: 22363.8, change: 0.45, previous_close: 22363.35,
      percent_change: 0, high: 22363.8, low: 22363.8})});
    expect(view.kpis.find(k => k.id === 'nifty').sub).toContain('+0.002%');
    expect(view.kpis.find(k => k.id === 'breadth').sub).toContain('pre-open · as of 09:09:30 · 30 s');
    expect(view.kpis.find(k => k.id === 'breadth').sub).not.toContain('last session close');
  });
  it('does not claim a zero-width pre-open tick is a day range', () => {
    const html = renderToStaticMarkup(<IndexTile row={indexRow('NIFTY', {low: 22364.15, high: 22364.15, last: 22364.15})}
      phase={at('09:10:00')} selected={false} can={false} onSelect={() => {}} stale={false} rowAge={() => ''} />);
    expect(text(html)).toContain('L — H —');
  });
  it('India VIX before the open is the previous close, never a fresh value or a change', () => {
    const v = vixView({ current: 13.12, change: -0.28, percent_change: -2.09 }, at('08:55:00'));
    expect(v.sub).toBe('previous close 13.12 · updates from 09:15 · context only (D-005)');
    expect(v.sub).not.toContain('%');
    expect(vixView({ current: 12.84, percent_change: -2.13 }, at('11:00:00')).sub).toContain('▼ −2.13%');
  });
  it('the EARLY page shows the pre-open card with market facts and one readiness line to Session control', () => {
    const { html } = page(ist(D, '08:55:00'), { insight: insightAt('2026-10-07T15:30:00+05:30') });
    const t = text(html);
    expect(t).toContain('Pre-open · before you trade');
    expect(t).toContain('Gap NIFTY 50 (open vs previous close) UNAVAILABLE · pre-open prices from about 09:08');
    expect(t).toContain('previous close 13.12 · updates from 09:15');
    expect(t).toContain('GIFT Nifty not available from Kite');
    expect(t).toContain('Checks 1/2 · Services FAIL → Session and checks');
    expect(html).toMatch(/href="\/session"/);
    expect(t).not.toMatch(/ban list|Kite logged in/i);   // readiness is owned by Session control, not duplicated
  });
});

describe('09:16 on a gap day (must-fix 3)', () => {
  it('index rows carry "from open" and the range bar an open marker', () => {
    const p = at('09:20:00');
    expect(fromOpen(indexRow('NIFTY'), p).pts).toBeCloseTo(94.3, 6);
    expect(fromOpen(indexRow('NIFTY'), at('09:05:00'))).toBeNull();
    const { html } = page(ist(D, '09:20:00'));
    expect(html).toContain('data-testid="open-marker"');
    expect(text(html)).toContain('IN SESSION · entries to 15:15');   // T-874: no opening no-trade window
  });
  it('T-835 movers "vs open" ranks by the day open once trading opens; UNAVAILABLE without an open or before the open', () => {
    const session = {id: 'SESSION'};
    const m = movers(universe.items, 'open', 6, session);
    expect(m.unavailable).toMatch(/^UNAVAILABLE: no company quote carries today's open/);   // these items have no open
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
  it('15:20 greys the heatmap, movers, breadth and sectors with the auction window; indices say frozen', () => {
    const { view, html } = page(ist(D, '15:20:00'), { insight: insightAt(`${D}T15:14:58+05:30`) });
    expect(view.frozen).toBe('auction 15:15–15:35 · official close after 15:35 · these prices are frozen, not live');
    expect(view.indexFrozen).toBe('index frozen 15:15–15:35 · official close after 15:35');
    const t = text(html);
    expect(t).toContain('CLOSING AUCTION 15:15–15:35 · options trade to 15:40 · spot frozen');
    expect(html).toMatch(/data-testid="heat-age"[^>]*>auction 15:15–15:35/);
    expect(html).toContain('data-frozen="true"');
    expect(html).toContain('frozen in the closing auction. Open research.');
    expect(view.kpis.find(k => k.id === 'breadth').sub).toContain('frozen (auction)');
    expect(view.kpis.find(k => k.id === 'sectors').stale).toBe(true);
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
    expect(freshness(stamp, ist(D, '11:44:30'), 120, p)).toMatchObject({ stale: true, text: 'as of 11:42:07 · 2 min 23 s · STALE (over 120 s)' });
    expect(freshness(stamp, ist(D, '11:42:45'), null, p)).toMatchObject({ stale: true });
    expect(freshness(null, ist(D, '11:42:45'), 120, p).text).toBe('as of UNAVAILABLE (no quote timestamp)');
    expect(ageText(3725)).toBe('1 h 02 min');
  });
  it('after the close values are the session close, not "stale"', () => {
    const f = freshness(`${D}T15:35:00+05:30`, ist(D, '18:00:00'), 120, at('18:00:00'));
    expect(f.stale).toBe(false);
    expect(f.text).toBe('closed · index close 15:35 · F&O 15:40 · as of 15:35:00');
  });
});

describe('UNAVAILABLE paths', () => {
  it('daily budget: unreadable, a leg without a stop, then the server figure from GET /risk-day', () => {
    expect(dailyBudgetView(null, monitor, { riskError: 'HTTP 503' })).toMatchObject({ main: 'UNAVAILABLE', reason: 'HTTP 503' });
    const rb = { one_r: 6000, daily_budget_rupees: 18000, confirmed: true };
    // /risk-budget alone never carries the used figure: UNAVAILABLE names the endpoint that does
    expect(dailyBudgetView(rb, monitor).reason).toBe('daily budget unreadable (/api/orchestrator/risk-day)');
    expect(dailyBudgetView(rb, monitor, { riskDayError: 'timed out' }).reason).toBe('risk-day timed out');
    const rd = { used: 1794, daily_budget: 18000, one_r: 6000, used_pct: 10.0, unavailable: {} };
    const noStop = { ...monitor, active: [...monitor.active, { display_name: 'RELIANCE OCT 1420 CE', stop: null, current_stop: null, closing: false }] };
    const v = dailyBudgetView(rb, noStop, { riskDay: rd });
    expect(v.main).toBe('UNAVAILABLE');
    expect(v.reason).toBe('RELIANCE OCT 1420 CE has no stop, so the loss if every stop fills is not known');
    expect(dailyBudgetView(rb, monitor, { riskDay: { used: null, unavailable: { used: 'charges unknown on X' } } }).reason).toBe('charges unknown on X');
    const ok = dailyBudgetView(rb, monitor, { riskDay: rd });
    expect(ok.main).toBe('10.0 % · ₹1,794.00 of ₹18,000.00');
    expect(ok.sub).toContain('0.30 account R');
    expect(JSON.stringify([v, ok])).not.toMatch(/UNKNOWN|acct/);
  });
  it('T-513 (D-02): the live 9 Oct figures: /risk-budget without `daily` + /risk-day 175.3 % show what the desk shows', () => {
    // live 09:24 IST bodies (trimmed): /risk-budget has no `daily` key; /risk-day computes used / budget / used_pct
    const rb = { one_r: 1628.69, daily_budget_rupees: 4886.07, daily_limit_r: 3.0, confirmed: true, unavailable: {} };
    const rd = { daily_limit_r: 3.0, one_r: 1628.69, daily_budget: 4886.07, realised_net: 0.0, open_risk: 8563.48, used: 8563.48,
      remaining: -3677.41, used_pct: 175.3, unavailable: {},
      legs: [{ name: 'NIFTY 13th w OCT 22200 CE', pnl_at_stop: -8563.48, current_stop: 214.3 }] };
    const live = { ...monitor, active: [{ display_name: 'NIFTY 13th w OCT 22200 CE', stop: 119, current_stop: 214.3, closing: false }] };
    const v = dailyBudgetView(rb, live, { riskDay: rd });
    expect(v.main).toBe('175.3 % · ₹8,563.48 of ₹4,886.07');
    expect(v.pct).toBe(175.3);
    expect(v.used).toBe(8563.48);
    expect(v.sub).toContain('5.26 account R');
    expect(v.source).toBe('GET /api/orchestrator/risk-day');
    expect(POLL_PATHS.riskDay).toBe('/api/orchestrator/risk-day');   // the page polls the same endpoint as the desk
  });
  it('your day, readiness, breadth and events read UNAVAILABLE when their source is missing', () => {
    expect(yourDayView(null, 'timed out')).toEqual({ main: 'UNAVAILABLE', sub: 'timed out' });
    expect(yourDayView(monitor)).toMatchObject({ main: '−₹331.96', sub: 'realised net · open +₹356.75 gross' });
    expect(yourDayView({ closed_today: { day: { trades: 1, closed_net: -1 } } }).main).toBe('UNAVAILABLE: no Tracker contract rows');
    expect(readinessLine(null, 'HTTP 502').text).toBe('Checks UNAVAILABLE · HTTP 502');
    expect(breadthView({ data: {} }).main).toBe('UNAVAILABLE');
    expect(eventsView(null, 'timed out').text).toBe('UNAVAILABLE · timed out');
    expect(eventsView({ calendar: { events_today: [] } }).text).toContain('does not mean "safe"');
  });
  it('the page renders UNAVAILABLE with reasons when the desk and the index feed are down', () => {
    const { html } = page(ist(D, '11:00:00'), { monitor: { data: null, error: 'HTTP 503' }, insight: { data: null, error: 'Kite session expired' } });
    const t = text(html);
    expect(t).toContain('UNAVAILABLE · HTTP 503');
    expect(t).toContain('Kite session expired');
    expect(html).toContain('data-testid="daily-budget"');
  });
});

describe('from the desk', () => {
  it('CHASE is the risk gate\'s premium_chase limit; premium shows now vs entry with its age', () => {
    const f = premiumFacts(option('HDFCBANK', 10, 11.28), ist(D, '11:42:07'));
    expect(f.chase).toBe(true);
    expect(f.text).toBe('now 11.28 (ask) vs entry 10.00 (+12.8%) · 2 s');
    expect(premiumFacts(option('RELIANCE', 31.2, 30.1), ist(D, '11:42:07')).text).toContain('vs entry 31.20 (−3.5%)');
    expect(premiumFacts(option('X', 10, 10.5, null), ist(D, '11:42:07')).chase).toBe(false);   // no limit in the payload: never a number of ours
  });
  it('needs you counts unacknowledged CRITICAL alerts and labels "top 2 of 3"', () => {
    expect(criticalAlerts(monitor, { acks: [{ key: 'a2', acked: true }] }).map(a => a.event_id)).toEqual(['a1']);
    const d = deskSummary(monitor, { acks: [{ key: 'a2', acked: true }] }, ist(D, '11:42:07'));
    expect(d).toMatchObject({ critical: 1, toDecide: 3, topLabel: 'top 2 of 3' });
    const t = text(page(ist(D, '11:42:07')).html);
    expect(t).toContain('To approve · top 2 of 3');
    expect(t).toContain('CHASE');
    expect(t).toContain('Open the desk');
    expect(t).not.toMatch(/Approve\b|Reject\b|Buy research|Sell research/);
  });
});

describe('no chart request before opening; research drawer on demand', () => {
  it('the page polls no chart endpoint and renders no chart or drawer until a company is opened', () => {
    expect(Object.values(POLL_PATHS).some(p => /chart/i.test(p))).toBe(false);
    const { html } = page(ist(D, '11:00:00'));
    expect(html).not.toMatch(/<canvas|<svg[^>]*class="[^"]*recharts|company research/);
    const withDrawer = renderToStaticMarkup(<DashboardView view={buildView(inputs(ist(D, '11:00:00')))} ui={{ ...ui, research: 'BEL' }} set={set} universe={universe} now={ist(D, '11:00:00')} />);
    expect(withDrawer).toContain('BEL · company research');
  });
  it('no v2 source imports a chart library or a chart endpoint; research is requested only inside the drawer', () => {
    const dir = path.resolve(here, '../components/dashboard-v2');
    for (const file of readdirSync(dir).filter(f => /\.(js|jsx)$/.test(f))) {
      const src = readFileSync(path.join(dir, file), 'utf8');
      expect(src, file).not.toMatch(/lightweight-charts|recharts|chart-data|watch\/chart|ideas\/[^'"`]*\/chart/);
      if (file !== 'ResearchDrawer.jsx') expect(src, file).not.toMatch(/askResearch\(/);
    }
  });
  it('the drawer links to the Live chart page and states research is context only', () => {
    const t = text(renderToStaticMarkup(<DrawerBody symbol="BEL" item={universe.items[0]} indexName="NIFTY 50" now={ist(D, '15:15:09')} research={null} error="" onLocalPc={false} />));
    expect(t).toContain('Open in Live chart');
    expect(t).toContain('as of 15:14:59 · 10 s');
    expect(t).toContain('does not approve a trade');
    expect(liveChartHref('M&M')).toBe('/chart?symbol=M%26M');
  });
});

describe('the switch (?dash=v1 or v2, remembered; v2 is the default since D-30, 9 Oct)', () => {
  const store = (initial = {}) => { const m = new Map(Object.entries(initial)); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), m }; };
  it('query wins and is remembered; no query uses the remembered choice; default and storage failure are v2', () => {
    const s = store();
    expect(pickDashMode('v2', s)).toBe('v2');
    expect(s.m.get('mia.dash')).toBe('v2');
    expect(pickDashMode(null, s)).toBe('v2');
    expect(pickDashMode('v1', s)).toBe('v1');
    expect(s.m.get('mia.dash')).toBe('v1');
    expect(pickDashMode(null, s)).toBe('v1');
    expect(pickDashMode(null, store())).toBe('v2');
    expect(pickDashMode(null, { getItem: () => { throw new Error('blocked'); } })).toBe('v2');
    expect(pickDashMode('v2', { setItem: () => { throw new Error('blocked'); } })).toBe('v2');
    expect(queryChoice(['v2'])).toBe('v2');
    expect(queryChoice('v3')).toBeNull();
  });
  it('renders nothing until the remembered choice is known, and v2 for ?dash=v2', () => {
    expect(renderToStaticMarkup(<DashSwitch query={null} config={config} />)).toBe('');
    const v2 = renderToStaticMarkup(<DashSwitch query="v2" config={config} />);
    expect(v2).toContain('The market in one line');
    expect(v2).toContain('Current dashboard');
  });
  it('the page mounts the switch and keeps the current dashboard as the default', () => {
    const src = readFileSync(path.resolve(here, '../app/dashboard/page.jsx'), 'utf8');
    expect(src).toContain('DashSwitch');
    const sw = readFileSync(path.resolve(here, '../components/dashboard-v2/DashSwitch.jsx'), 'utf8');
    expect(sw).toContain('<SignalHeatmapDashboard />');
  });
  it('the "Try the new dashboard layout" link uses the readable accent colour, not the default dark blue (rehearsal 9 Oct)', () => {
    const sw = readFileSync(path.resolve(here, '../components/dashboard-v2/DashSwitch.jsx'), 'utf8');
    expect(sw).toMatch(/href="\?dash=v2" style=\{\{color: 'var\(--accent/);
  });
});

describe('teaching and phone', () => {
  it('Learn is OFF by default, remembered, and storage failures fall back to OFF', () => {
    const m = new Map(); const s = { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) };
    expect(readLearn(s)).toBe(false);
    writeLearn(true, s);
    expect(readLearn(s)).toBe(true);
    expect(readLearn({ getItem: () => { throw new Error('x'); } })).toBe(false);
  });
  it('every KPI has a why?; Learn ON adds the page\'s own notes; glossary covers this page\'s terms', () => {
    const { html } = page(ist(D, '11:00:00'));
    expect((html.match(/aria-label="Why: /g) || []).length).toBeGreaterThanOrEqual(6);
    expect(html).not.toContain('<b>Learn</b>');
    const learn = renderToStaticMarkup(<DashboardView view={buildView(inputs(ist(D, '11:00:00')))} ui={{ ...ui, learn: true, glossary: true }} set={set} universe={universe} now={ist(D, '11:00:00')} />);
    expect(learn).toContain('A colour is a move, not a signal');
    for (const term of ['India VIX', 'Breadth', 'Previous close', 'Gap', 'Day range', 'Frozen / auction']) expect(text(learn)).toContain(term);
    expect(learn).not.toMatch(/max pain|PCR|OI build/i);
  });
  it('phone: tabs Indices / Movers / Desk, Needs you in the top four, heatmap and sectors hidden', () => {
    const { html } = page(ist(D, '11:00:00'));
    expect(text(html)).toMatch(/Indices Movers Desk/);
    const css = readFileSync(path.resolve(here, '../components/dashboard-v2/DashboardV2.module.css'), 'utf8');
    const phone = css.slice(css.indexOf('@media (max-width: 779px)'));
    expect(phone).toContain("[data-region='heat']");
    expect(phone).toContain(".kpi[data-kpi='needs'] { order: 2; }");
    expect(phone).toMatch(/\.drawer \{ display: none|\.drawer[^{]*\{ display: none/);
  });
  it('uses NSE index names', () => {
    expect(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(s => indexName({ symbol: s })))
      .toEqual(['NIFTY 50', 'NIFTY BANK', 'NIFTY FINANCIAL SERVICES', 'NIFTY MIDCAP SELECT']);
  });
});

