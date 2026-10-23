import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { parseYamlSubset, phaseAt, phaseLabel, dayStatus } from '../components/dashboard/schedule.js';
import {
  freshness, gapFor, movers, premiumFacts, yourDayView, toApprove,
  breadthView, fromOpen, indexName, eventsView, ageText,
} from '../components/dashboard/model.js';
// T-1399 / T-1402: open risk, India VIX and the index prices moved to the shell's Market & status panel, CRITICAL alerts
// to the Alert box: their checks below read those owners (one fact, one place)
import { openRiskView, indicesView } from '../components/shell/market-panel.js';
import { criticalAlertKeys } from '../components/alerts-global/model.js';
import { QUERY_KEYS } from '../hooks/query-core';
import { sectionValue } from '../components/dashboard/server-config.js';
import { WHY, GLOSSARY } from '../components/dashboard/teaching.js';
import { POLL_PATHS } from '../components/dashboard/useDashboard.js';
import { buildView, DashboardView } from '../components/dashboard/Dashboard.jsx';
import { dashboardKpis } from '../components/dashboard/template.js';
import { DrawerBody, liveChartHref } from '../components/dashboard/ResearchDrawer.jsx';
import LiveValue, {nextTick} from '../components/dashboard/LiveValue.jsx';
import {dashboardPollIntervals} from '../components/dashboard/useDashboardData.js';
import {GlossaryBody, HeatBody, IndexToday} from '../components/dashboard/parts.jsx';

// T-395 Dashboard. Config fixtures are MIA's REAL config files (schedule, calendar, risk.yaml, ideas.yaml), so a
// schedule change moves these phases with it. Market payloads below are SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const CONFIG = path.resolve(here, '../../config');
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
    // T-1402: the page toolbar is gone (one-layout template); the whole page still never says it
    expect(page(ist(D, '11:00:00')).html).not.toContain('Read-only (remote)');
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
  it('keeps the final panel shape while the first index and company responses load', () => {
    // T-1402: the template reserves the KPI strip and the grid; the cards are placed once, when the reads that decide
    // which cards exist have answered (no card appears and then moves). Old check: index and heatmap skeleton tiles.
    const {view, html} = page(ist(D, '11:00:00'), {monitor: {data: null, error: ''}});
    expect(view.cardsPending).toBe(true);
    expect(html).toMatch(/data-ui-page="Dashboard"/);
    expect((html.match(/data-kpi="/g) || []).length).toBe(6);
    expect(html).not.toMatch(/data-card="/);
    expect(html).toMatch(/data-kpi="day"[^>]*data-age="pending"/);   // My day says loading, never UNAVAILABLE (T-547)
    const heat = renderToStaticMarkup(<HeatBody universe={{name: 'NIFTY 50', items: [], status: 'LOADING'}} groups={[]}
      mode="sector" onOpen={noop} frozen="" fresh={{text: ''}} />);
    expect(heat).toContain('aria-label="Loading companies"');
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
const ui = { selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', moversSide: 'up', why: '', glossary: false, phoneTab: 'idx', research: '' };
const noop = () => {};
const set = { selected: noop, heatMode: noop, moversBasis: noop, moversSide: noop, why: noop, glossary: noop, phoneTab: noop, research: noop };
const inputs = (now, extra = {}) => ({ config, now, insight: insightAt(`${D}T11:42:07+05:30`), universe, catalogue: { rows: [] },
  monitor: { data: monitor, error: '' }, acks: { data: { acks: [{ key: 'a2', acked: true }] }, error: '' }, risk: { data: null, error: 'HTTP 503' },
  plan: { data: null, error: 'HTTP 404' }, today: { data: { checks: [{ name: 'Zerodha session', status: 'PASS' }, { name: 'Services', status: 'FAIL' }] } }, ui, ...extra });
const page = (now, extra = {}) => {
  const view = buildView(inputs(now, extra));
  return { view, html: renderToStaticMarkup(<DashboardView view={view} ui={extra.ui || ui} set={set} universe={extra.universe || universe} now={now} />) };
};

describe('pre-open honesty (must-fix 1)', () => {
  it('uses the API last_session close and signed move fields before the first tick', () => {
    const {view, html} = page(ist(D, '08:00:00'), {insight: insightAt(`${D}T06:00:00+05:30`, {
      last: 22811.35, change: 0, percent_change: 0,
      last_session: {date: '2026-10-07', close: 22811.35, previous_close: 22888.95, change: -77.6, change_pct: -0.34},
    })});
    expect(view.indexRows[0]).toMatchObject({last: 22811.35, change: -77.6, percent_change: -0.34, move_label: 'last session · 2026-10-07'});
    expect(html).toContain('last session · 2026-10-07');
    // T-1399: the price and its move are shown once, in the Market & status panel (tests/shell.test.jsx: last session too)
    expect(html).not.toContain('−77.60');
  });

  it('shows a short start-time label before F&O pre-open prices arrive', () => {
    const row = indexRow('NIFTY', { timestamp: `${D}T09:09:30+05:30` });
    expect(gapFor(row, at('08:55:00')).text).toBe('Pre-open prices from about 09:08');
    expect(gapFor(row, at('09:05:00')).text).toBe('Pre-open prices from about 09:08');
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
    // T-1402: the index move is the panel's (shell.test.jsx); on this page the small move is the Gap KPI, sign kept
    const gap = dashboardKpis(view).find(k => k.id === 'gap');
    expect(gap.changeValue).toBeCloseTo((22363.8 / 22363.35 - 1) * 100, 6);
    expect(gap.change).toBe('gap up');
    expect(view.indexFresh.text).toContain('pre-open · as of 09:09:30 · 30 s');
    expect(view.indexFresh.text).not.toContain('last session close');
  });
  it('does not claim a zero-width pre-open tick is a day range', () => {
    const html = renderToStaticMarkup(<IndexToday row={indexRow('NIFTY', {low: 22364.15, high: 22364.15, last: 22364.15})}
      phase={at('09:10:00')} can={false} onSelect={() => {}} />);
    expect(text(html)).toContain('Low — · High —');
    expect(html).toContain('aria-label="Day range unavailable"');
  });
  it('India VIX before the open is the previous close, never a fresh value or a change', () => {
    // T-1399: India VIX is one row of the Market & status panel (the Dashboard has no VIX tile)
    const vixAt = (vix, phase) => indicesView({indices: {indices: [], vix}}, ist(D, '08:55:00'), phase).rows.find(r => r.name === 'India VIX');
    const v = vixAt({ current: 13.12, change: -0.28, percent_change: -2.09 }, at('08:55:00'));
    expect(v).toMatchObject({last: '13.12', change: '—'});
    expect(v.title).toBe('India VIX previous close · updates when the session opens · context only');
    expect(JSON.stringify(v)).not.toMatch(/2\.09|0\.28/);
    expect(vixAt({ current: 12.84, percent_change: -2.13 }, at('11:00:00')).change).toBe('▼ −2.13%');
    expect(page(ist(D, '08:55:00')).html).not.toMatch(/India VIX|data-kpi="vix"/);
  });
  it('the EARLY page shows the pre-open card with market facts (readiness is in the app shell, T-1141)', () => {
    const { html } = page(ist(D, '08:55:00'), { insight: insightAt('2026-10-07T15:30:00+05:30') });
    const t = text(html);
    expect(t).toContain('Before you trade');   // T-1402: the pre-open card of the template
    expect(t).toContain('Gap NIFTY 50 (open vs previous close) Pre-open prices from about 09:08');
    // the VIX previous close is in the Market & status panel (checked above with indicesView)
    expect(t).toContain('GIFT Nifty not available from Kite');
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
    expect(at('09:20:00').id).toBe('SESSION');
    expect(html).not.toContain('data-testid="phase-pill"'); // phase is shown by the shell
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
    const t = text(html);
    expect(view.phase.id).toBe('AUCTION');
    // T-1399: the index freeze is said once, by the Market & status panel's session (AUCTION, cash and index frozen)
    expect(t).not.toContain('index frozen 15:15–15:35');
    // T-1402: the heatmap, sectors and breadth cards each say the auction window (the old heat-age chip is the card's)
    expect(html).toMatch(/data-card="heat"[\s\S]*auction 15:15–15:35/);
    expect(html).toContain('data-frozen="true"');
    expect(html).toContain('frozen in the closing auction. Open research.');
    expect(html).toMatch(/data-testid="sector-bars"[^>]*data-stale="true"|data-stale="true"[^>]*data-testid="sector-bars"/);
    expect(view.dashboardStale).toBe(true);   // the company-quote figures (sectors, movers) are not live during the auction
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
    expect(freshness(null, ist(D, '11:42:45'), 120, p).text).toBe('as of UNAVAILABLE (no quote timestamp)');
    expect(ageText(3725)).toBe('1 h 2 min');
  });
  it('after the close values are the session close, not "stale"', () => {
    const f = freshness(`${D}T15:35:00+05:30`, ist(D, '18:00:00'), 120, at('18:00:00'));
    expect(f.stale).toBe(false);
    expect(f.text).toBe('as of 15:35:00');
  });
});

describe('UNAVAILABLE paths', () => {
  // T-1399: open risk is shown once, in the shell's Market & status panel (the Dashboard has no open-risk tile); the
  // T-885 rules below now check that panel's view of the same GET /risk-day body
  it('open risk at the stops (T-885): unreadable, a leg without a stop, then the server figure from GET /risk-day', () => {
    expect(openRiskView(null, { error: 'risk-day HTTP 503' })).toMatchObject({ text: 'Open risk not known', title: 'risk-day HTTP 503', state: 'unavailable' });
    expect(openRiskView(null).title).toBe('risk-day unreadable');
    // T-882 /risk-day shape: no daily budget or 1R; open_risk is a fact
    const rd = { used: 1794, open_risk: 1794, daily_budget: null, one_r: null, used_pct: null, unavailable: { daily_budget: 'removed (T-882)' },
      legs: [{ name: 'NIFTY 25200 CE', pnl_at_stop: -1794, current_stop: 85 }] };
    const v = openRiskView({ ...rd, legs: [...rd.legs, { name: 'RELIANCE OCT 1420 CE', pnl_at_stop: null, current_stop: null }] });
    expect(v.state).toBe('unavailable');
    expect(v.title).toBe('RELIANCE OCT 1420 CE has no stop, so the loss if every stop fills is not known');
    expect(openRiskView({ open_risk: null, legs: [], unavailable: { used: 'charges unknown on X' } }).state).toBe('none');
    expect(openRiskView({ open_risk: null, legs: [{ name: 'X', current_stop: 1 }], unavailable: { used: 'charges unknown on X' } }).title).toBe('charges unknown on X');
    const ok = openRiskView(rd);
    expect(ok).toMatchObject({ text: 'Open 1 · risk ₹1,794 at stops', risk: 1794, state: 'ok' });
    expect(ok.title).toContain('If every open stop fills, from your entry, charges and slippage included');
    expect(JSON.stringify([v, ok])).not.toMatch(/UNKNOWN|acct|account R|budget|1R|%/);
  });
  it('T-513 (D-02): the live 9 Oct figures on the T-882 shape: /risk-day open risk shows what the desk shows', () => {
    const rd = { one_r: null, daily_budget: null, realised_net: 0.0, open_risk: 8563.48, used: 8563.48,
      remaining: null, used_pct: null, unavailable: { daily_budget: 'removed (T-882)' },
      legs: [{ name: 'NIFTY 13th w OCT 22200 CE', pnl_at_stop: -8563.48, current_stop: 214.3 }] };
    const v = openRiskView(rd);
    expect(v.text).toBe('Open 1 · risk ₹8,563 at stops');   // KPI money: whole rupees (the drawer and Trades keep paise)
    expect(v.risk).toBe(8563.48);
    expect(QUERY_KEYS.riskDay).toEqual(['orchestrator', '/api/orchestrator/risk-day']);   // the panel reads the desk's endpoint, one key
  });
  it('your day, readiness and breadth show unavailable; events use plain fallback copy', () => {
    expect(yourDayView(null, 'timed out')).toEqual({ main: 'UNAVAILABLE', sub: 'timed out' });
    expect(yourDayView(monitor)).toMatchObject({ main: '−₹331.96', sub: 'realised net · open +₹356.75 gross' });
    expect(yourDayView({ closed_today: { day: { trades: 1, closed_net: -1 } } }).main).toBe('UNAVAILABLE: No trades closed today');
    // T-1141 / T-1399: readiness and system health are shown once, by the Market panel's health pill
    // (tests/t1330-system-health.test.js); the Dashboard no longer repeats them or polls for them
    const html = page(ist(D, '11:00:00')).html;
    expect(html).not.toMatch(/data-testid="readiness"|readinessReserve|System \d+\/\d+/);
    expect(html).not.toContain('Index prices · ');   // T-1399: the index price age is in the Market & status panel
    expect(html).not.toContain('Kite indices');
    expect(Object.keys(POLL_PATHS)).not.toContain('sessionToday');
    expect(breadthView({ data: {} }).main).toBe('UNAVAILABLE');
    expect(eventsView(null, 'timed out').text).toBe('Events unavailable');
    expect(eventsView({ calendar: { events_today: [] } }).text).toBe('No market events listed for today');
    expect(eventsView({ calendar: { events_today: [] } }).detail).toContain('not a safety signal');
  });
  it('the page renders UNAVAILABLE with reasons when the desk and the index feed are down', () => {
    const { html } = page(ist(D, '11:00:00'), { monitor: { data: null, error: 'HTTP 503' }, insight: { data: null, error: 'Kite session expired' } });
    const t = text(html);
    expect(html).toMatch(/data-kpi="day"[^>]*aria-label="[^"]*HTTP 503/);   // My day says why (the desk monitor is down)
    expect(t).toContain('Kite session expired');   // the index cards say why
    expect(html).not.toContain('data-testid="open-risk"');   // T-1399: open risk is the Market panel's (checked above)
    expect(html).not.toContain('data-testid="daily-budget"');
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
    // T-1399: CRITICAL alerts are shown once, in the Alert box, which pins the unacknowledged ones (AlertBox.jsx, its
    // e2e specs); the Dashboard keeps the ideas waiting on the Desk
    expect(criticalAlertKeys(monitor)).toEqual(['a1', 'a2']);
    const d = toApprove({ ...monitor, queue: { items: monitor.queue.items.slice(0, 2) } }, ist(D, '11:42:07'));
    expect(d).toMatchObject({ count: 3, label: 'top 2 of 3' });
    expect(toApprove(monitor, ist(D, '11:42:07')).label).toBe('3');
    const t = text(page(ist(D, '11:42:07')).html);
    expect(t).toContain('To approve · 3');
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
    expect(t).toContain('as of 15:14:59 · 10 s');
    expect(t).toContain('does not approve a trade');
    expect(liveChartHref('M&M')).toBe('/chart?symbol=M%26M');
  });
});

describe('one canonical dashboard', () => {
  it('mounts the dashboard directly, regardless of retired query and storage choices', () => {
    const source = readFileSync(path.resolve(here, '../app/dashboard/page.jsx'), 'utf8');
    expect(source).toContain('<Dashboard config={config} />');
    expect(source).not.toMatch(/DashSwitch|pickDashMode/);
  });
  it('does not offer a link to the retired layout', () => {
    const {html} = page(ist(D, '11:00:00'));
    expect(html).not.toContain('?dash=v1');
  });
});

describe('teaching and phone', () => {
  it("every KPI has a why? and Help explains the page terms", () => {
    // T-1402: every KPI carries its why (the "?" mark; the words open in the KPI's drawer) and the glossary is a drawer
    // opened from the heatmap card's footer
    const { view, html } = page(ist(D, '11:00:00'));
    const kpis = dashboardKpis(view);
    expect(kpis).toHaveLength(6);
    for (const k of kpis) expect(k.help, k.id).toBeTruthy();
    expect((html.match(/class="ui-q" aria-hidden="true">\?</g) || []).length).toBeGreaterThanOrEqual(6);
    expect(html).not.toContain('<b>Learn</b>');
    expect(text(html)).toContain('Glossary');
    const glossary = renderToStaticMarkup(<GlossaryBody />);
    for (const term of ['India VIX', 'Breadth', 'Previous close', 'Gap', 'Day range', 'Frozen / auction']) expect(text(glossary)).toContain(term);
    expect(glossary).not.toMatch(/max pain|PCR|OI build/i);
  });
  it('phone: tabs Indices / Movers / Desk, Needs you in the top four, heatmap and sectors hidden', () => {
    const { html } = page(ist(D, '11:00:00'));
    expect(text(html)).toMatch(/Indices Movers Desk/);
    const css = readFileSync(path.resolve(here, '../components/dashboard/Dashboard.module.css'), 'utf8');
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



describe('plain dashboard toolbar and session wording', () => {
  it('repeats no session, close or price age (T-1399: the Market & status panel has them) and offers one Help entry', () => {
    const {html} = page(ist(D, '20:00:00'));
    expect((text(html).match(/index close 15:35/g) || []).length).toBeLessThanOrEqual(1);
    expect(html).not.toContain('data-testid="phase-pill"');
    expect(html).not.toContain('data-testid="kite-age"');
    expect(html).not.toContain('data-kpi="vix"');
    expect(text(html)).toContain('Glossary');   // T-1402: the page's one help entry (the app Help and tour are in the ? menu)
    expect(text(html)).not.toMatch(/Learn OFF|Tour|\b[DT]-\d{3}\b/);
  });
  it('explains every why and glossary entry without internal IDs', () => {
    for (const value of [...Object.values(WHY), ...GLOSSARY.flat()]) expect(value).not.toMatch(/\b[DT]-\d{3}\b/);
  });
});
