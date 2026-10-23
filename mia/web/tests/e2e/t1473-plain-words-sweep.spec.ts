import {test, expect, type Page} from './support/test';
import * as P from '../../lib/ui-core/plain-words.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import {AT as DASH_AT, MONITOR, mockBackends as mockDashboard} from './support/dashboard-fixtures';
import {AT as CHART_AT, mockBackends as mockChart} from './support/chart-fixtures';
import {mockTrades} from './support/trades-fixtures';
import {REGISTER} from './support/strategy-register-fixture';
import * as F from '../market-insight-fixtures.js';

// T-1473 (owner 23 Oct 21:00: "on UI we still have no understandable text, can we get them removed and put meaningful
// context instead"): every page and view at 1366x768 on SIMULATED data with a fixed clock, then every KPI drawer and every
// card drawer of it, must show no internal code in its visible text: no SCREAMING_CASE or snake_case word
// (NO_RECORDED_REPORTS, KITE_LIVE, time_facts, risk.yaml option_quality.min_option_oi ...), no UNCALIBRATED /
// UNVALIDATED, no "name match", "not measured" or "unversioned". The words come from lib/ui-core/plain-words.js; the raw
// code may stay in a title tooltip. Tickers, CE/PE, GTT, LTP, P&L, IST, SHADOW, OI, VIX and F&O have no underscore, so
// they pass. Fails on the old build (System › Jobs read NO_RECORDED_REPORTS, News "RELIANCE · name match", Options
// "score neutral · not measured", the shell "Version unversioned", ...).
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const FORBIDDEN = P.FORBIDDEN_SOURCE as string;

type Finding = {token: string; where: string; text: string};

/** Forbidden tokens in the visible text of the page (text nodes of rendered elements; CSS text-transform ignored). */
async function scan(page: Page, where: string, root = 'body'): Promise<Finding[]> {
  const rows = await page.evaluate(([src, sel]) => {
    const rx = new RegExp(src, 'g');
    const out: {token: string; text: string; el: string}[] = [];
    const walk = document.createTreeWalker(document.querySelector(sel) || document.body, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const text = n.textContent || '';
      if (!text.trim()) continue;
      const el = n.parentElement;
      if (!el || el.closest('script,style,noscript,template')) continue;
      if (el.getClientRects().length === 0) continue;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none') continue;
      for (const m of text.matchAll(rx)) out.push({token: m[0], text: text.trim().slice(0, 140), el: `${el.tagName.toLowerCase()}.${String(el.className).slice(0, 40)}`});
    }
    return out;
  }, [FORBIDDEN, root] as const);
  return rows.map(r => ({token: r.token, where: `${where} <${r.el}>`, text: r.text}));
}

/** The page, then each visible KPI and each card title drawer one by one (opened, scanned, closed with Esc). */
async function sweep(page: Page, label: string): Promise<Finding[]> {
  const found = await scan(page, label);
  const targets = [
    ...(await page.locator('.ui-kpi:not([data-kpi-hidden])').all()).map((l, i) => ({l, name: `KPI ${i + 1}`})),
    ...(await page.locator('.ui-card-title').all()).map((l, i) => ({l, name: `card ${i + 1}`})),
  ];
  for (const t of targets) {
    if (!(await t.l.isVisible())) continue;
    await t.l.click({timeout: 5000}).catch(() => undefined);
    const drawer = page.locator('.ui-drawer[data-open="true"]');
    if (await drawer.count()) {
      await expect(drawer).toBeVisible();
      found.push(...(await scan(page, `${label} › ${t.name} drawer`, '.ui-drawer[data-open="true"]')));
      await page.keyboard.press('Escape');
      await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
    }
  }
  return found;
}

async function settle(page: Page) {
  await expect(page.locator('[data-shell="app"]')).toBeAttached({timeout: 40_000});
  await page.waitForLoadState('networkidle');
  const kpis = page.locator('.ui-kpis');
  if (await kpis.count()) await expect(kpis.first()).toHaveAttribute('data-kpi-ready', 'true', {timeout: 40_000});
}

const report = (rows: Finding[]) => [...new Map(rows.map(r => [`${r.token}|${r.text}`, `${r.token}  @ ${r.where}: "${r.text}"`])).values()];

async function at(page: Page, when: Date | string) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(when));
}

// ---- page mocks (SIMULATED; shapes as the page specs that own them) ----
const NEWS = {items: [
  {id: 'rates', title: 'Rates and currency update (fixture)', url: 'https://publisher.test/rates', source: 'Google News RSS | The Economic Times', publishedAt: iso(20 * 60_000),
    region: 'IN', tickers: ['RELIANCE'], verification: {sourceCount: 3}, indiaImpact: [{channel: 'Rates / currency / capital flows', interpretation: 'Global rates may affect the rupee.'}]},
  {id: 'bank', title: 'Bank results beat estimates (fixture)', url: 'https://publisher.test/bank', source: 'Wire | Publisher', publishedAt: iso(50 * 60_000), region: 'IN', tickers: ['SBIN'], verification: {sourceCount: 1}},
  {id: 'global', title: 'Global markets steady (fixture)', url: 'https://publisher.test/global', source: 'Wire | Publisher', publishedAt: iso(3 * 3600_000), region: 'Global', verification: {sourceCount: 1}},
], total: 3, page: {hasMore: false, nextOffset: null}, fetchedAt: iso(60_000),
  ingestion: {sourceCount: 4, activeSources: 5, sourcesCompleted: 5, refreshing: false, errors: [{source: 'Reuters India RSS (fixture)', error: 'fetch_timeout_cancelled'}]}};
const JOBS = ['backtest_run', 'fetch_history', 'certify', 'ban_list', 'market_events', 'snapshot', 'reports', 'retention']
  .map((job, i) => ({job, module: `batch.${job}`, session: '2026-10-22', status: i === 2 ? 'FAILED' : 'SUCCESS', started_at: iso(30_000_000), finished_at: iso(29_000_000)}));
const BATCH = {observed_at: iso(20_000), alerts: [{severity: 'WARNING', kind: 'BACKTEST_RESULTS_STALE', job: 'backtest_run', at: iso(3600_000)}], jobs: JOBS,
  minute_history_data: {session: '2026-10-22', state: 'SYNCED', files_with_session: 235, files_total: 235}, backtest_results: {state: 'CURRENT', stale: false}};
const OPS_BATCHES = {observed_at: iso(20_000), jobs: [
  {id: 'decision-report', name: 'Daily decision report', owner: 'MIA batch scheduler', status: 'NO_RECORDED_REPORTS', href: '/system', history: []},
  {id: 'worker', name: 'Minute recorder', owner: 'MIA batch scheduler', status: 'WORKER_RUNNING', href: '/system', last_run_at: iso(60_000), duration_ms: 1500, interval_seconds: 60, history: []},
]};
const fam = (family: string, side: string, trades: number, rs: number | null) => ({family, side, trades, expectancy_rs: rs, t1_rate: 0.5,
  from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED'});
const FAMILIES = {state: 'OK', config_version: 'e19781d65813', run: {run_id: 'r1', started_at: iso(16 * 3600_000), finished_at: iso(15 * 3600_000), status: 'COMPLETE'},
  freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21', message: 'Backtest results are current (through Wed 21 Oct).'},
  basis: 'Modelled trades on the development sessions, net rupees per trade after modelled costs. Replay data, not live results.',
  families: [fam('INTRADAY_BREAKDOWN', 'PE', 46635, -390), fam('STAGED_BREAKOUT', 'CE', 955, 140)]};
const PAPER = (kind: string) => ({status: 'OK', kind, live_rows: 198, min_n: 30, freshness: {stale: false}, sessions: ['2026-10-21', '2026-10-22'], runs: [{built_at: iso(3600_000)}],
  cells: [{family: kind === 'LIVE' ? 'STAGED_BREAKOUT' : 'REPLAY_BREAKOUT', rule_version: 'r3', gate_verdict: 'PASS', split: kind === 'LIVE' ? 'HOLDOUT' : 'REPLAY', status: 'INSUFFICIENT_SAMPLE', n: 3, hits: 2, min_n: 30}]});

async function mockSystem(page: Page) {
  await mockShell(page);
  await page.route('**/api/operations/board', r => r.fulfill(json({...BOARD_AI_ON, computed_at: iso(5_000)})));
  await page.route('**/api/orchestrator/batch-health', r => r.fulfill(json(BATCH)));
  await page.route('**/operations/batches', r => r.fulfill(json(OPS_BATCHES)));
  await page.route('**/batch/daily', r => r.fulfill(json({items: []})));
  await page.route('**/system/links', r => r.fulfill(json({items: [{name: 'Orchestrator', status: 'UP', ms: 12}], observed_at: iso(20_000)})));
  await page.route('**/api/orchestrator/strategy-register*', r => r.fulfill(json(REGISTER)));
  await page.route('**/ai/model', r => r.fulfill(json({state: 'loaded', checked_at: iso(30_000), models: [{name: 'qwen2.5:7b-instruct'}]})));
  await page.route('**/api/orchestrator/settings-overview', r => r.fulfill(json({generated_at: iso(1000), settings: [
    {key: 'rules.trading_mode', label: 'Trading mode', value: 'SHADOW', group: 'Safety'},
    {key: 'ideas.monitoring.quote_stale_seconds', label: 'Quote stale after', value: '60', group: 'Alerts'}]})));
}

const PAGES: {name: string; path: string; when: Date | string; mock: (page: Page) => Promise<void>}[] = [
  {name: 'Dashboard', path: '/dashboard', when: DASH_AT, mock: async page => { await mockDashboard(page, MONITOR); await page.route('**/api/news*', r => r.fulfill(json(NEWS))); }},
  {name: 'Trades › Today', path: '/personal-trades', when: SHELL_NOW, mock: page => mockTrades(page)},
  {name: 'Trades › History', path: '/personal-trades?tab=history', when: SHELL_NOW, mock: page => mockTrades(page)},
  {name: 'Holdings', path: '/portfolio', when: SHELL_NOW, mock: page => mockTrades(page)},
  {name: 'Options', path: '/market-insight', when: F.NOW, mock: async page => {
    await mockShell(page);
    await page.route('**/api/market-insight/context*', r => r.fulfill(json(F.CONTEXT_CONFIG)));
    await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
    await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
    await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
    await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
    await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
    await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
    await page.route('**/api/market-insight/confluence/*', r => r.fulfill(json(F.CONFLUENCE)));
  }},
  {name: 'Charts', path: '/chart', when: CHART_AT, mock: page => mockChart(page)},
  {name: 'News › India', path: '/news', when: SHELL_NOW, mock: async page => {
    await mockShell(page);
    await page.route('**/api/operations/board', r => r.fulfill(json(BOARD_AI_ON)));
    await page.route(u => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), r => r.fulfill(json(NEWS)));
  }},
  {name: 'News › World', path: '/news?tab=world', when: SHELL_NOW, mock: async page => {
    await mockShell(page);
    await page.route('**/api/operations/board', r => r.fulfill(json(BOARD_AI_ON)));
    await page.route(u => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), r => r.fulfill(json(NEWS)));
  }},
  {name: 'News › Knowledge', path: '/news?tab=knowledge', when: SHELL_NOW, mock: mockSystem},
  ...['/backtesting', '/backtesting?tab=test-day', '/backtesting?tab=run', '/paper-ledger'].map(path => ({name: `Backtest ${path}`, path, when: SHELL_NOW, mock: async (page: Page) => {
    await mockShell(page);
    await page.route('**/api/orchestrator/backtest/families*', r => r.fulfill(json(FAMILIES)));
    await page.route(u => u.pathname.endsWith('/api/orchestrator/paper-ledger'), r => r.fulfill(json(PAPER(new URL(r.request().url()).searchParams.get('kind') || 'LIVE'))));
    await page.route('**/api/orchestrator/replay/alert-check*', r => r.fulfill(json({days: ['2026-10-21'], seconds_per_day: 211, label: 'TEST / HISTORICAL REPLAY'})));
  }})),
  ...['/system', '/system?view=checks', '/system?view=settings', '/system?view=jobs', '/system?view=accounts', '/system?tab=ai']
    .map(path => ({name: `System ${path}`, path, when: SHELL_NOW, mock: mockSystem})),
  {name: 'Desk (framed)', path: '/orchestrator', when: SHELL_NOW, mock: async page => {
    await mockShell(page);
    await page.route('**/orchestrator-ui**', r => r.fulfill({status: 200, contentType: 'text/html', body: '<!doctype html><html lang="en"><body><main>SIMULATED Desk</main></body></html>'}));
  }},
];

for (const p of PAGES) {
  test(`T-1473 ${p.name} at 1366x768: no internal code in the visible text, page and drawers`, async ({page}) => {
    test.setTimeout(120_000);
    await at(page, p.when);
    await p.mock(page);
    await page.goto(p.path);
    await settle(page);
    expect(report(await sweep(page, p.name)), `${p.name}: internal codes on screen`).toEqual([]);
  });
}

test('T-1473 the shared map: a code reads in words and keeps the raw code for the tooltip', () => {
  expect(P.plain('NO_RECORDED_REPORTS')).toEqual({text: 'no report yet', title: 'NO_RECORDED_REPORTS'});
  expect(P.plainText('enforcement unknown risk.yaml option_quality.min_option_oi')).toBe('enforcement unknown risk settings: minimum option OI');
  expect(P.plainText('Pinned NIFTY')).toBe('Pinned NIFTY');
  expect(P.internalTokens('NIFTY 25200 CE · GTT · LTP · P&L · IST · SHADOW · OI · VIX · F&O')).toEqual([]);
  expect(P.internalTokens('WORKER_RUNNING · time_facts · UNCALIBRATED')).toEqual(['WORKER_RUNNING', 'time_facts', 'UNCALIBRATED']);
});
