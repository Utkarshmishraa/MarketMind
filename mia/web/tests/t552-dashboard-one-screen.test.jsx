import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { parseYamlSubset } from '../components/dashboard/schedule.js';
import { sectionValue } from '../components/dashboard/server-config.js';
import { buildView, DashboardView } from '../components/dashboard/Dashboard.jsx';
import { fetchStaged, STAGED_MS } from '../components/dashboard/useDashboard.js';

// T-552 (one screen, visuals over text) and T-547 (loading, not UNAVAILABLE, before the first answer). Config is MIA's
// real config; market and desk payloads are SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const CONFIG = path.resolve(here, '../../config');
const css = readFileSync(path.resolve(here, '../components/dashboard/Dashboard.module.css'), 'utf8');
const config = {
  schedule: parseYamlSubset(readFileSync(path.join(CONFIG, 'session_schedule.yaml'), 'utf8')),
  calendar: JSON.parse(readFileSync(path.join(CONFIG, 'market_calendar.json'), 'utf8')),
  staleSeconds: sectionValue(readFileSync(path.join(CONFIG, 'ideas.yaml'), 'utf8'), 'monitoring', 'quote_stale_seconds'),
  rules: {},
};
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
  closed_today: { day: { trades: 2, closed_net: -331.96, unrealised: 356.75, open_legs: 1 }, items: [
    {net_today: -400, net_today_basis: 'gross − charges'}, {net_today: 68.04, net_today_basis: 'gross − charges'},
  ] } };
const ui = { selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', moversSide: 'up', learn: false, why: '', tour: 0, glossary: false, phoneTab: 'idx', research: '' };
const noop = () => {};
const set = Object.fromEntries(['selected', 'heatMode', 'moversBasis', 'moversSide', 'toggleLearn', 'why', 'tour', 'glossary', 'phoneTab', 'research'].map(k => [k, noop]));
const render = (extra = {}) => {
  const view = buildView({ config, now: NOW, insight, universe, catalogue: { rows: [] }, monitor: { data: monitorData, error: '' }, acks: { data: { acks: [] }, error: '' },
    riskDay: { data: { daily_budget: null, one_r: null, used: 2210.4, open_risk: 2210.4, used_pct: null }, error: '' }, plan: { data: null, error: 'HTTP 404' },
    today: { data: { checks: [] } }, ui, ...extra });
  return renderToStaticMarkup(<DashboardView view={view} ui={ui} set={set} universe={universe} now={NOW} />);
};
const region = (html, testid) => {
  const start = html.indexOf(`data-testid="${testid}"`);
  expect(start, testid).toBeGreaterThan(-1);
  return html.slice(start, start + 2500);
};
const uiCss = readFileSync(path.resolve(here, '../lib/ui-core/ui.css'), 'utf8');
const kpi = (html, id) => html.match(new RegExp(`<button[^>]*data-kpi="${id}"[^>]*>`))?.[0] || '';

// T-1402: the T-552 board became the one-layout template (KPI strip + card grid, T-1394 section 3). The one-screen
// rules are the template's (ui.css; geometry e2e: t1394-components, t552-dashboard-single-screen); this file keeps
// the Dashboard's own checks on it.
describe('T-552 one screen: the layout fills the viewport height', () => {
  it('the root is the full-height one-screen column and the board a grid that takes the rest', () => {
    const html = render();
    expect(html).toMatch(/<main class="[^"]*_screen_[^"]*"[^>]*data-page="dashboard"/);
    expect(html).toContain('data-ui-page="Dashboard"');
    expect(html).toMatch(/class="ui-grid"/);
    expect(uiCss).toMatch(/\.ui-page\s*\{[^}]*height:\s*100%;[^}]*display:\s*grid;\s*grid-template-rows:\s*var\(--kpi-h\) minmax\(0, 1fr\)/);
    expect(uiCss).toMatch(/\.ui-grid\s*\{[^}]*flex:\s*1;\s*min-height:\s*0/);
  });
  it('every panel stretches to its cell and scrolls inside only when it overflows', () => {
    expect(uiCss).toMatch(/\.ui-card-body\s*\{[^}]*overflow:\s*auto;[^}]*flex:\s*1;\s*min-height:\s*0/);
    const html = render();
    for (const id of ['n50', 'bank', 'breadth', 'plan', 'sectors', 'moves', 'news', 'heat']) expect(html, id).toMatch(new RegExp(`data-card="${id}"`));
    expect(html).toContain('aria-label="NIFTY 50 companies, price move only"');
    expect(css).not.toMatch(/28vh/);
  });
});

describe('T-552 visuals from the data already on the page', () => {
  it('index cards carry the move from the open and a day-range bar; no line without its own data', () => {
    const html = render();
    expect((html.match(/data-testid="index-range"/g) || []).length).toBe(2);
    expect(html).toMatch(/title="Now against today's open" data-dir="up"|data-dir="up" title="Now against today's open"/);   // NIFTY above its open
    expect(html).toMatch(/title="Now against today's open" data-dir="down"|data-dir="down" title="Now against today's open"/);   // BANK NIFTY below
    expect(text(html)).toContain('Low 25,061.00');
    expect(html).not.toMatch(/<polyline/i);   // the day line is drawn only from its own read (T-1412); none was given
  });
  it('breadth is a stacked bar sized from the counts, with the quoted n', () => {
    const b = region(render(), 'breadth-bar');
    expect(b).toContain('aria-label="31 advancing, 18 declining of 49 quoted"');
    expect(b).toMatch(/data-dir="up" style="width:63\.26/);
    expect(b).toMatch(/data-dir="down" style="width:36\.73/);
  });
  it('the heatmap fills its cell; sectors and movers are bars on one scale', () => {
    const html = render();
    expect((region(html, 'heatmap').match(/Open research\./g) || []).length).toBe(4);
    const sectors = region(html, 'sector-bars');
    expect(sectors).toContain('Best Capital Goods ▲ +1.85%, worst IT ▼ −0.93%');
    expect(sectors).toMatch(/left:50%;width:50%/);   // the biggest |avg| spans the half-track
    expect(region(html, 'movers-bars')).toMatch(/BEL[\s\S]*width:100%/);
  });
  it('"My day" is one KPI (net after charges, wins of trades); the alerts and desk counts left the page', () => {
    const html = render();
    expect(kpi(html, 'day')).toMatch(/aria-label="My day, net · −₹332 · 1 of 2 won/);
    // T-1399: CRITICAL alerts are in the Alert box and the open / waiting counts on the Desk; no "Needs you" chips here
    expect(html).not.toContain('data-testid="needs-chips"');
  });
  it('honest states stay: UNAVAILABLE with the reason when the desk is down', () => {
    const html = render({ monitor: { data: null, error: 'HTTP 503' } });
    expect(kpi(html, 'day')).toMatch(/aria-label="My day, net · [^"]*HTTP 503/);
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
  it('the page shows loading… (not UNAVAILABLE) until the monitor answers, then the values', () => {
    const loading = render({ monitor: { data: null, error: '' } });
    expect(kpi(loading, 'day')).toMatch(/data-age="pending"/);
    expect(kpi(loading, 'day')).toMatch(/aria-label="My day, net · …/);
    expect(kpi(loading, 'day')).not.toContain('UNAVAILABLE');
    // open risk loads in the Market panel (shell.test.jsx: "Open risk …" while /risk-day has not answered)
    const loaded = render();
    expect(kpi(loaded, 'day')).toContain('−₹332');
    expect(loaded).not.toMatch(/Daily budget|account R|1R/);
    const failed = render({ monitor: { data: null, error: 'timed out' } });
    expect(kpi(failed, 'day')).toMatch(/aria-label="My day, net · [^"]*timed out/);
    expect(kpi(failed, 'day')).not.toMatch(/data-age="pending"/);
  });
});
