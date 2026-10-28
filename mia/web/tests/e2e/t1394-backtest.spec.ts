import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-1403 P6 (T-1394 section 6.7): Backtest on the one-layout template, tabs Idea families · Paper · Test a day · Run a
// test in the header. SIMULATED nightly results and paper ledger (REPLAY / PAPER labels), fixed clock, layout numbers from
// the one config. Fails on the old page: one table card with its own results tabs, Paper evidence and the run form side
// by side (CLS 0.18 live), "Unproven" next to a negative figure. FUNCTIONAL: KPIs from families / freshness / paper cells,
// one card per family with rupees after costs, the older-rules label, the examples in the drawer. UX: one screen, no
// shift, KPI count from the config.
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const ex = {wins: [{rank: 0, symbol: 'NIFTY', contract: 'NIFTY26OCT25200CE', entry_at: '2026-10-01T10:15:00+05:30', entry: 120, stop: 108, t1: 140, outcome: 'T1_BEFORE_STOP', net_rupees: 1210}],
  losses: [{rank: 0, symbol: 'RELIANCE', contract: 'RELIANCE', entry_at: '2026-09-30T11:00:00+05:30', entry: 1400, stop: 1388, t1: 1424, outcome: 'STOP_FIRST', exit_reason: 'STOP', net_rupees: -840}]};
const fam = (family: string, side: string, trades: number, rs: number | null, t1: number | null) => ({family, side, trades, expectancy_rs: rs, t1_rate: t1,
  from_session: rs === null ? null : '2016-10-21', to_session: rs === null ? null : '2026-10-01', certification: 'NOT_CERTIFIED', examples: rs === null ? undefined : ex});
const FAMILIES = (state = 'OK') => ({
  state, config_version: 'e19781d65813', older_note: state === 'OLDER_VERSION' ? 'These results were built for an older version of the rules or code; tonight\'s run rebuilds them.' : undefined,
  run: {run_id: 'r1', started_at: iso(16 * 3600_000), finished_at: iso(15 * 3600_000), status: 'COMPLETE'},
  freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21', message: 'Backtest results are current (through Wed 21 Oct).'},
  basis: 'Modelled trades on the development sessions, net rupees per trade after modelled costs. Replay data, not live results.',
  families: [fam('INTRADAY_BREAKDOWN', 'PE', 46635, -390, 0.45), fam('STAGED_BREAKDOWN', 'PE', 5320, -360, 0.57),
    fam('INTRADAY_BREAKOUT', 'CE', 2410, -85, 0.5), fam('STAGED_BREAKOUT', 'CE', 955, 140, 0.64)],
});
const PAPER = (kind: string) => ({status: 'OK', kind, live_rows: 198, min_n: 30, freshness: {stale: false}, sessions: ['2026-10-21', '2026-10-22'],
  runs: [{built_at: iso(3600_000)}],
  cells: [{family: kind === 'LIVE' ? 'STAGED_BREAKOUT' : 'REPLAY_BREAKOUT', rule_version: 'r3', gate_verdict: 'PASS', split: kind === 'LIVE' ? 'HOLDOUT' : 'REPLAY',
    status: 'INSUFFICIENT_SAMPLE', n: 3, hits: 2, min_n: 30}]});

async function open(page: Page, path: string, {size = LAYOUT.viewports.laptop, state = 'OK'} = {}) {
  await page.setViewportSize({width: size.w, height: size.h});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/orchestrator/backtest/families*', route => route.fulfill(json(FAMILIES(state))));
  await page.route(u => u.pathname.endsWith('/api/orchestrator/paper-ledger'), route => route.fulfill(json(PAPER(new URL(route.request().url()).searchParams.get('kind') || 'LIVE'))));
  await page.route('**/api/orchestrator/test-day/runs*', route => route.fulfill(json({days: ['2026-10-21'], runs: [], label: 'TEST / HISTORICAL REPLAY (SIMULATED)'})));
  await page.addInitScript(() => {
    (window as any).__cls = 0;
    new PerformanceObserver(l => { for (const e of l.getEntries() as any[]) if (!e.hadRecentInput) (window as any).__cls += e.value; }).observe({type: 'layout-shift', buffered: true});
  });
  await page.goto(path);
}

const facts = (page: Page) => page.evaluate(() => ({
  scroll: document.scrollingElement!.scrollHeight > innerHeight + 1,
  cut: [...document.querySelectorAll<HTMLElement>('.ui-kpi:not([data-kpi-hidden]) .ui-kpi-value')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent),
  cls: (window as any).__cls as number,
}));

for (const [size, bp] of [[LAYOUT.viewports.laptop, '1366'], [LAYOUT.viewports.desktop, '1920']] as const) {
  test(`T-1403 Backtest › Idea families at ${size.w}x${size.h}: KPIs, one card per family in rupees after costs, one screen`, async ({page}) => {
    await open(page, '/backtesting', {size});
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
    await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Idea families'})).toHaveAttribute('aria-current', 'page');
    for (const name of ['Paper', 'Test a day', 'Run a test']) await expect(page.getByTestId('page-tabs').getByRole('link', {name, exact: true})).toBeVisible();
    await expect(page.locator('.ui-kpi:not([data-kpi-hidden])')).toHaveCount(LAYOUT.bp[bp].kpis);
    await expect(page.locator('[data-kpi="families"]')).toContainText('4');
    await expect(page.locator('[data-kpi="made"]')).toContainText('1');
    await expect(page.locator('[data-kpi="lost"]')).toContainText('3');
    await expect(page.locator('[data-kpi="trades"]')).toContainText('55,320');
    await expect(page.locator('[data-kpi="through"]')).toContainText('21 Oct');
    await expect(page.locator('[data-kpi="paper"]')).toHaveAttribute('aria-label', /Paper results · 3 · minimum 30 to judge/);
    const card = page.locator('[data-card="fam-INTRADAY_BREAKDOWN-PE"]');
    await expect(card).toContainText('−₹390');
    await expect(card).toContainText('Lost money in testing');
    await expect(card).toContainText('LOST MONEY');
    await expect(page.getByTestId('backtest-families')).not.toContainText('Unproven');
    await expect(page.locator('[data-card="fam-STAGED_BREAKOUT-CE"]')).toContainText('Made money');
    await expect(page.locator('[data-card="how"]')).toContainText('REPLAY');
    expect(await page.locator('.ui-card').count()).toBeLessThanOrEqual(LAYOUT.maxCards);
    const f = await facts(page);
    expect(f.scroll, 'nothing scrolls the page').toBe(false);
    expect(f.cut, 'no KPI value is cut off').toEqual([]);
    expect(f.cls, 'no layout shift').toBeLessThanOrEqual(0.001);
  });
}

test('T-1403 Backtest › Idea families: the examples open in the drawer; an older rules version is labelled', async ({page}) => {
  await open(page, '/backtesting', {state: 'OLDER_VERSION'});
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
  await expect(page.locator('[data-kpi="through"]')).toContainText('rules changed');   // T-2079: the shared wording (lib/ui-core/backtest-status.js)
  await expect(page.locator('[data-kpi="through"]')).toHaveAttribute('data-state', 'act');
  await expect(page.locator('[data-card="version"]')).toContainText('OLDER VERSION');
  await page.locator('[data-card="fam-STAGED_BREAKOUT-CE"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer');
  await expect(drawer).toHaveAttribute('data-open', 'true');
  await expect(drawer.getByTestId('backtest-examples')).toContainText('RELIANCE');
  await expect(drawer.getByRole('link', {name: 'Chart ↗'}).first()).toHaveAttribute('href', /\/(chart|market-insight)\?/);
});

test('T-1403 Backtest › Paper: the paper ledger on the template, PAPER label, LIVE and REPLAY apart', async ({page}) => {
  await open(page, '/paper-ledger');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Paper'})).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('[data-kpi="rows"]')).toContainText('198');
  await expect(page.locator('[data-kpi="replay"]')).toContainText('1');
  await expect(page.getByTestId('paper-ledger-banner')).toContainText('PAPER / SIMULATED');
  await expect(page.getByTestId('paper-ledger-cells')).toContainText('Too few trades to judge');
  await page.getByRole('button', {name: 'Replay scores'}).click();
  await expect(page.getByTestId('paper-ledger-banner')).toContainText('REPLAY / SIMULATED');
  expect((await facts(page)).scroll).toBe(false);
});

test('T-1923 Backtest › Test a day runs recorded sessions; Run a test keeps the engine, saved runs, replay and my strategies', async ({page}) => {
  const posts: string[] = [];
  page.on('request', r => { if (r.method() === 'POST') posts.push(r.url()); });
  await open(page, '/backtesting?tab=test-day');
  await expect(page.getByTestId('backtest-test-day-runs')).toBeVisible();
  await expect(page.getByTestId('test-day-run')).toBeVisible();
  expect(posts).toEqual([]);
  await page.goto('/backtesting?tab=run');
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Run a test'})).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('form', {name: 'Run a backtest'})).toBeVisible({timeout: 30_000});
  await expect(page.getByPlaceholder('e.g. RELIANCE')).toHaveValue('');
  await expect(page.locator('[data-card="saved"]')).toContainText('Type a symbol to see its runs.');
  await expect(page.getByTestId('test-day-card')).toBeVisible();
  await expect(page.locator('[data-card="mine"]')).toBeVisible();
  expect((await facts(page)).scroll).toBe(false);
});
