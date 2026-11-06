import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { buildView, DashboardView } from '../components/dashboard/Dashboard.jsx';
import { dashboardKpis } from '../components/dashboard/template.js';
import { DashboardPrint } from './dashboard-print.jsx';
import { fetchStaged, STAGED_MS } from '../components/dashboard/useDashboard.js';
import { configContext } from './support/config-context.js';

// T-552 (one screen, visuals over text) and T-547 (loading, not UNAVAILABLE, before the first answer). Config is MIA's
// real config (the Orchestrator's config/context answer, T-1208); market and desk payloads are SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const css = readFileSync(path.resolve(here, '../components/dashboard/Dashboard.module.css'), 'utf8');
const { schedule, calendar, staleSeconds } = configContext();
const config = { schedule, calendar, staleSeconds, rules: {} };
const D = '2026-10-08';
const NOW = Date.parse(`${D}T11:42:09+05:30`);
const TS = `${D}T11:42:07+05:30`;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const row = (symbol, extra) => ({ symbol, name: symbol, last: 25184.3, change: 104.7, percent_change: 0.42, open: 25090, high: 25201, low: 25061, previous_close: 25079.6, timestamp: TS, ...extra });
const insight = { error: '', data: { indices: [row('NIFTY'), row('BANKNIFTY', { last: 56412.1, change: -101.6, percent_change: -0.18, open: 56450, high: 56598, low: 56301, previous_close: 56513.7 })],
  vix: { current: 13.12, percent_change: -2.09 }, breadth: { advances: 31, declines: 18, ratio: 1.72, constituents_quoted: 49 } } };
const item = (symbol, pct, sector) => ({ symbol, sector, currentPrice: 100, dayChangePct: pct, quoteStatus: 'VALID', quoteTimestamp: TS });
const universe = { name: 'NIFTY 50', status: 'OK', error: '', items: [item('BEL', 2.05, 'Capital Goods'), item('LT', 1.65, 'Capital Goods'), item('INFY', -1.12, 'IT'), item('TCS', -0.74, 'IT')] };
const monitorData = { as_of: TS, counts: { queue: 3, active: 1, waiting: 2 }, queue: { items: [] },
  alerts: [{ event_id: 'a1', tier: 'critical', name: 'BANKNIFTY 56500 PE' }], active: [{ display_name: 'NIFTY 25200 CE', stop: 80, current_stop: 85 }],
  closed_today: { day: { trades: 2, closed_net: -400, unrealised: 356.75, open_legs: 1,
    day_net: { value: -331.96, realised: -618.71, unrealised: 356.75, charges: 70, legs: 3, state: 'LIVE', stale: false, as_of: TS, label: 'live' } }, items: [
    {net_today: -400, net_today_basis: 'gross − charges'}, {net_today: 68.04, net_today_basis: 'gross − charges'},
  ] } };
const ui = { selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', moversSide: 'up', learn: false, why: '', tour: 0, glossary: false, phoneTab: 'idx', research: '' };
const noop = () => {};
const set = Object.fromEntries(['selected', 'heatMode', 'moversBasis', 'moversSide', 'toggleLearn', 'why', 'tour', 'glossary', 'phoneTab', 'research'].map(k => [k, noop]));
const view = (extra = {}) => buildView({ config, now: NOW, insight, universe, catalogue: { rows: [] }, monitor: { data: monitorData, error: '' }, acks: { data: { acks: [] }, error: '' },
    riskDay: { data: { daily_budget: null, one_r: null, used: 2210.4, open_risk: 2210.4, used_pct: null }, error: '' }, plan: { data: null, error: '' },
    today: { data: { checks: [] } }, ui, ...extra });
const render = (extra = {}) => renderToStaticMarkup(<DashboardPrint view={view(extra)} ui={ui} set={set} universe={universe} now={NOW} />);
const region = (html, testid) => {
  const start = html.indexOf(`data-testid="${testid}"`);
  expect(start, testid).toBeGreaterThan(-1);
  return html.slice(start, start + 2500);
};

// T-1402 (T-1394 6.1): the one screen is the one-layout template now (KPI strip, card grid that fills the screen, drawer;
// the zones are checked in the browser by t1394-dashboard.spec.ts and t1394-components.spec.ts). These keep the T-552
// visuals-from-data checks on the cards' contents.
describe('T-552 one screen on the template', () => {
  it('the page is the template: a KPI strip and a card grid inside the page scope', () => {
    const html = renderToStaticMarkup(<DashboardView view={view()} ui={ui} set={set} universe={universe} now={NOW} />);
    expect(html).toContain('data-ui-page="Dashboard"');
    expect(html).toMatch(/data-kpi="gap"[\s\S]*data-kpi="news"/);   // T-2507: the design's order, Opening gap first
    expect(css).not.toMatch(/28vh/);
  });
});

describe('T-552 visuals from the data already on the page', () => {
  it('index cards carry the day range bar with low and high; no price (the Market panel has it)', () => {
    const html = render();
    expect(html).toMatch(/data-card="n50"[\s\S]*data-card="bank"/);
    expect(text(html)).toMatch(/25,061/);
    expect(text(html)).not.toContain('25,184.3');
  });
  // T-2507 (design 8.2): the Breadth card repeated the Stocks up / down KPI; the KPI is the one place
  it('breadth is the KPI only, with the quoted n (no second Breadth card)', () => {
    expect(dashboardKpis(view()).find(k => k.id === 'stocks')).toMatchObject({value: '31 / 18', change: 'of 49'});
    expect(render()).not.toMatch(/data-card="breadth"|data-testid="breadth-bar"/);
  });
  it('the heatmap opens research per company; sectors and movers are bars on one scale', () => {
    const html = render();
    expect((region(html, 'heatmap').match(/Open research\./g) || []).length).toBe(4);
    const sectors = region(html, 'sector-bars');
    expect(sectors).toMatch(/Capital Goods[\s\S]*\+1\.85%/);
    expect(sectors).toMatch(/left:50%;width:50%/);   // the biggest |avg| spans the half-track
    expect(region(html, 'movers-bars')).toMatch(/BEL[\s\S]*width:100%/);
  });
  // T-2507 (design 3 / 8.2): the day net is Trades' (Net today); the Dashboard shows no My day KPI or drawer
  it('the day net is not on the Dashboard; the ideas waiting are one line linking to the Desk', () => {
    expect(dashboardKpis(view()).map(k => k.id)).not.toContain('day');
    const html = render();
    expect(text(html)).not.toMatch(/My day|−₹332|critical · \d+ to decide/);
    expect(text(region(html, 'desk-waiting'))).toMatch(/^data-testid="desk-waiting"> None verified · 3 on watch ›/);
  });
  it('honest states stay: the reason in words when the index feed is down', () => {
    const kpi = dashboardKpis(view({ insight: { data: null, error: 'Kite session expired' } })).find(k => k.id === 'stocks');
    expect(kpi.value).toBeNull();
    expect(kpi.reason).toContain('Kite session expired');
  });
});

describe('T-547 loading before the first answer, UNAVAILABLE only for a real error', () => {
  it('a slow first answer is retried on a longer stage; a real error is returned at once', async () => {
    const calls = [];
    const slow = async attempt => { calls.push(attempt); if (attempt === 0) throw new Error('timed out'); return { ok: true }; };
    await expect(fetchStaged(slow)).resolves.toEqual({ ok: true });
    expect(calls).toEqual([0, 1]);
    expect(STAGED_MS[1]).toBeGreaterThan(STAGED_MS[0]);
    const failing = []; const bad = async attempt => { failing.push(attempt); throw new Error('HTTP 503'); };
    await expect(fetchStaged(bad)).rejects.toThrow('HTTP 503');
    expect(failing).toEqual([0]);
    const always = async () => { throw new Error('timed out'); };
    await expect(fetchStaged(always)).rejects.toThrow('timed out');   // the last stage still times out: reported
    await expect(fetchStaged(always, { hasData: true })).rejects.toThrow('timed out');   // after data: an error, values kept
  });
  it('the page shows loading (not UNAVAILABLE) until the first answers, then the values', () => {
    const v = view({ insight: { data: null, error: '' }, plan: { data: null, error: '' } });
    for (const id of ['gap', 'stocks']) expect(dashboardKpis(v).find(k => k.id === id)).toMatchObject({ loading: true, value: null });
    expect(dashboardKpis(view({ monitor: { data: null, error: '' } })).find(k => k.id === 'stocks').value).toBe('31 / 18');
    expect(view({ monitor: { data: null, error: '' } }).cardsPending).toBe(true);
    expect(text(render())).not.toMatch(/Daily budget|account R|1R/);
  });
});
