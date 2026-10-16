import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { parseYamlSubset } from '../components/dashboard-v2/schedule.js';
import { sectionValue } from '../components/dashboard-v2/server-config.js';
import { buildView, DashboardView } from '../components/dashboard-v2/DashboardV2.jsx';
import { fetchStaged, STAGED_MS } from '../components/dashboard-v2/useDashV2.js';

// T-552 (one screen, visuals over text) and T-547 (loading, not UNAVAILABLE, before the first answer). Config is MIA's
// real config; market and desk payloads are SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const CONFIG = path.resolve(here, '../../../../config');
const css = readFileSync(path.resolve(here, '../components/dashboard-v2/DashboardV2.module.css'), 'utf8');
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
    riskDay: { data: { daily_budget: null, one_r: null, used: 2210.4, open_risk: 2210.4, used_pct: null }, error: '' }, plan: { data: null, error: '' },
    today: { data: { checks: [] } }, ui, ...extra });
  return renderToStaticMarkup(<DashboardView view={view} ui={ui} set={set} universe={universe} now={NOW} />);
};
const region = (html, testid) => {
  const start = html.indexOf(`data-testid="${testid}"`);
  expect(start, testid).toBeGreaterThan(-1);
  return html.slice(start, start + 2500);
};
const pcBlock = css.slice(css.indexOf('@media (min-width: 1181px) {'), css.indexOf('@media (min-width: 1181px) and (max-height'));

describe('T-552 one screen: the layout fills the viewport height', () => {
  it('the root is the full-height one-screen column and the board a grid that takes the rest', () => {
    const html = render();
    expect(html).toMatch(/<main class="[^"]*_screen_[^"]*"[^>]*data-layout="one-screen"/);
    expect(html).toContain('data-testid="dash-board"');
    expect(pcBlock).toMatch(/\.screen\s*\{[^}]*height:\s*100%[^}]*overflow:\s*hidden/);
    expect(pcBlock).toMatch(/\.board\s*\{[^}]*flex:\s*1 1 0[^}]*display:\s*grid[^}]*align-items:\s*stretch/);
    expect(pcBlock).toMatch(/grid-template-rows:\s*minmax\(0, 1fr\)/);
  });
  it('every panel stretches to its cell and scrolls inside only when it overflows', () => {
    expect(pcBlock).toMatch(/\.panel\s*\{[^}]*display:\s*flex[^}]*flex-direction:\s*column[^}]*height:\s*100%/);
    expect(pcBlock).toMatch(/\.fillBody\s*\{[^}]*flex:\s*1 1 0[^}]*overflow-y:\s*auto/);
    const html = render();
    for (const label of ['Movers', 'From the desk', 'Sectors']) expect(html).toMatch(new RegExp(`<section class="[^"]*_panel_[^"]*" aria-label="${label}"`));
    expect(html).toMatch(/<section class="[^"]*_panel_[^"]*" aria-label="NIFTY 50 companies, price move only"/);
    expect(css).not.toMatch(/28vh/);
  });
});

describe('T-552 visuals from the data already on the page', () => {
  it('index tiles carry the change colour and a day-range bar; no invented sparkline', () => {
    const html = render();
    expect((html.match(/data-testid="index-range"/g) || []).length).toBe(2);
    expect(html).toMatch(/_idxTile_[^"]*" data-dir="up"/);
    expect(html).toMatch(/_idxTile_[^"]*" data-dir="down"/);
    expect(text(html)).toContain('L 25,061.00');
    expect(html).not.toMatch(/sparkline|<polyline/i);   // the index feed has no intraday series; none is drawn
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
  it('"Your day" is KPI tiles and "Needs you" count chips', () => {
    const html = render();
    const day = text(region(html, 'your-day-tiles'));
    expect(day).toContain('Realised net −₹331.96');
    expect(day).toContain('Open (gross) +₹356.75');
    const needs = text(region(html, 'needs-chips'));
    expect(needs).toMatch(/1 critical 3 to decide 1 active 2 waiting/);
  });
  it('honest states stay: UNAVAILABLE with the reason when the desk is down', () => {
    const html = render({ monitor: { data: null, error: 'HTTP 503' } });
    expect(text(region(html, 'needs-chips'))).toContain('UNAVAILABLE · HTTP 503');
    expect(text(region(html, 'your-day-tiles'))).toContain('UNAVAILABLE');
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
    const loading = render({ monitor: { data: null, error: '' }, riskDay: { data: null, error: '' } });
    const day = text(region(loading, 'your-day-tiles'));
    expect(day).toContain('loading…');
    expect(day).not.toContain('UNAVAILABLE');
    expect(text(region(loading, 'needs-chips'))).toContain('loading… · waiting for the desk monitor');
    expect(text(region(loading, 'open-risk'))).toContain('loading…');
    expect(text(region(loading, 'open-risk'))).not.toMatch(/^UNAVAILABLE/);
    const loaded = render();
    expect(text(region(loaded, 'your-day-tiles'))).toContain('−₹331.96');
    expect(text(region(loaded, 'open-risk'))).toContain('₹2,210.40');
    expect(loaded).not.toMatch(/Daily budget|account R|1R/);
    const failed = render({ monitor: { data: null, error: 'timed out' } });
    expect(text(region(failed, 'needs-chips'))).toContain('UNAVAILABLE · timed out');
  });
});
