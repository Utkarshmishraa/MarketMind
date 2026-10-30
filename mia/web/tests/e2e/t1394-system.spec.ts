import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import {orderSections} from '../../lib/urgency.js';

// T-1403 P5 (T-1394 section 6.8): System › Health and its tabs on the one-layout template. SIMULATED operations board,
// nightly jobs and Kite status, fixed clock, layout numbers from the one config. Fails on the old page: the overview was
// three folding columns with its own title, tab row, "GET /api/operations/board" text, the session block and a 56 KB
// settings read on load (CLS 0.39 live). FUNCTIONAL: the six KPIs from their fields with ages, one card per service,
// the Kite login and ban list, the nightly jobs, every setting searchable on demand. UX: one screen at 1366 and 1920,
// no layout shift, KPI count from the config, the tabs in the header.
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const JOBS = ['backtest_run', 'fetch_history', 'certify', 'ban_list', 'market_events', 'snapshot', 'reports', 'retention']
  .map((job, i) => ({job, module: `batch.${job}`, session: '2026-10-22', status: i === 2 ? 'FAILED' : 'SUCCESS', started_at: iso(30_000_000), finished_at: iso(29_000_000)}));
const BATCH = {observed_at: iso(20_000), alerts: [], jobs: JOBS,
  minute_history_data: {session: '2026-10-22', state: 'SYNCED', files_with_session: 235, files_total: 235},
  backtest_results: {state: 'CURRENT', stale: false}};

async function open(page: Page, path: string, size = LAYOUT.viewports.laptop, seen: string[] = [], session?: Record<string, unknown>) {
  await page.setViewportSize({width: size.w, height: size.h});
  await page.clock.setFixedTime(SHELL_NOW);
  page.on('request', r => seen.push(new URL(r.url()).pathname));
  await mockShell(page, session ? {session} : {});
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/operations/board', route => route.fulfill(json({...BOARD_AI_ON, computed_at: iso(5_000)})));
  await page.route('**/api/orchestrator/batch-health', route => route.fulfill(json(BATCH)));
  // T-2124 (ac9c23216) added the Data collection card and its read; a healthy SIMULATED answer keeps it information, so
  // the warnings below stay the jobs and services this fixture degrades (unmocked, the read fails and the card warns)
  await page.route('**/api/operations/data-collection', route => route.fulfill(json({level: 'ok', headline: 'Every dataset is complete (SIMULATED)',
    datasets: [], computed_at: iso(5_000)})));
  await page.route('**/api/orchestrator/settings-overview', route => route.fulfill(json({generated_at: iso(1000),
    settings: Array.from({length: 30}, (_, i) => ({key: `SETTING_${i}`, label: i === 7 ? 'Signal engine mode' : `Setting ${i}`, value: i === 7 ? 'observe' : String(i), group: `Group ${i % 3}`}))})));
  await page.addInitScript(() => {
    (window as any).__cls = 0;
    new PerformanceObserver(l => { for (const e of l.getEntries() as any[]) if (!e.hadRecentInput) (window as any).__cls += e.value; }).observe({type: 'layout-shift', buffered: true});
  });
  await page.goto(path);
}

for (const [phase, session] of [['preopen', {mode: 'PRE_OPEN'}], ['session', {mode: 'LIVE'}], ['closed', {mode: 'CLOSED'}]] as const) {
  test(`T-1876 System Health follows ${phase} order.json; faulting service leads as Act now`, async ({page}) => {
    await open(page, '/system?view=services', LAYOUT.viewports.laptop, [], session);
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
    const cards = page.locator('.ui-grid > .ui-card');
    const rows = await cards.evaluateAll(els => els.map(el => ({id: el.getAttribute('data-card'), urgency: el.getAttribute('data-urgency')})));
    const ids = rows.map(row => row.id);
    const levels = Object.fromEntries(rows.map(row => [row.id, row.urgency]));
    expect(ids).toEqual(orderSections('system', phase, id => levels[id]).filter(id => ids.includes(id)));
    expect(rows[0].urgency).toBe('act');
    await expect(page.locator('[data-card="svc-web"]')).toHaveAttribute('data-urgency', 'act');
    expect(rows.filter(row => row.urgency === 'watch')).toHaveLength(3); // Jobs, Market data and the Jobs service are warnings.
  });
}

const screenFacts = (page: Page) => page.evaluate(() => ({
  scroll: document.scrollingElement!.scrollHeight > innerHeight + 1,
  cut: [...document.querySelectorAll<HTMLElement>('.ui-kpi:not([data-kpi-hidden]) .ui-kpi-value')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent),
  cls: (window as any).__cls as number,
}));

for (const [size, bp] of [[LAYOUT.viewports.laptop, '1366'], [LAYOUT.viewports.desktop, '1920']] as const) {
  test(`T-1403 System › Health at ${size.w}x${size.h}: six KPIs with ages, one card per service, one screen, no shift`, async ({page}) => {
    const seen: string[] = [];
    await open(page, '/system?view=services', size, seen);
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
    await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Health'})).toHaveAttribute('aria-current', 'page');
    await expect(page.locator('.ui-kpi:not([data-kpi-hidden])')).toHaveCount(LAYOUT.bp[bp].kpis);
    await expect(page.locator('[data-kpi="overall"]')).toContainText('Slow');
    // T-1445: fresh = no ticking age (was '5 s'); the exact time is in the tooltip
    await expect(page.locator('[data-kpi="overall"] .ui-kpi-age')).toHaveText('');
    await expect(page.locator('[data-kpi="overall"]')).toHaveAttribute('title', /updated \d\d:\d\d:\d\d/);
    await expect(page.locator('[data-kpi="kite"]')).toContainText('06:00');
    await expect(page.locator('[data-kpi="kite"]')).toContainText('tomorrow');
    await expect(page.locator('[data-kpi="jobs"]')).toContainText('7 / 8');
    await expect(page.locator('[data-kpi="jobs"]')).toHaveAttribute('data-state', 'act');   // one job failed: WARN, as the board's Jobs card says (T-1623)
    await expect(page.locator('[data-kpi="incidents"]')).toContainText('1 need');
    await expect(page.locator('[data-kpi="kiteuse"]')).toContainText('Near limit');
    // one card per platform service (the AI one is System › AI); the degrading reason travels with it
    for (const id of ['decisions', 'live-signals', 'market-data', 'server', 'trades', 'jobs', 'web']) await expect(page.locator(`[data-card="svc-${id}"]`)).toBeVisible();
    await expect(page.locator('[data-card="svc-ai"]')).toHaveCount(0);
    await expect(page.getByTestId('system-card-market-data')).toHaveAttribute('data-degrading', 'true');
    await expect(page.locator('[data-card="jobs"]')).toContainText('backtest run');
    await expect(page.locator('[data-card="kite"]').getByRole('link', {name: /Broker accounts and imports/})).toHaveAttribute('href', '/system?view=accounts');
    await expect(page.locator('[data-card="kite"]').getByText('Load F&O ban list')).toBeVisible();
    // removed: the old title row, tab row, endpoint text, session block; settings are not read on load
    await expect(page.getByText('GET /api/operations/board')).toHaveCount(0);
    await expect(page.locator('[data-system-section="health"]')).toHaveCount(0);
    await expect(page.getByRole('navigation', {name: 'System views'})).toHaveCount(0);
    // (the 56 KB settings list renders only when opened; the shell's own mode read of the same endpoint is not this page's)
    await expect(page.getByTestId('system-settings')).toHaveCount(0);
    expect(seen.filter(p => p.endsWith('/api/operations/summary')), 'Kite API use comes from the board header').toEqual([]);
    const f = await screenFacts(page);
    expect(f.scroll, 'nothing scrolls the page').toBe(false);
    expect(f.cut, 'no KPI value is cut off').toEqual([]);
    expect(f.cls, 'no layout shift').toBeLessThanOrEqual(0.001);
  });
}

test('T-1403 System › Health: every setting opens in the drawer, searchable; Kite API use is the drawer of its KPI', async ({page}) => {
  const seen: string[] = [];
  await open(page, '/system?view=services', LAYOUT.viewports.laptop, seen);
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
  await page.locator('[data-card="settings"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer');
  await expect(drawer).toHaveAttribute('data-open', 'true');
  await expect(drawer.getByTestId('system-settings')).toContainText('Group 0');
  await drawer.getByRole('searchbox', {name: 'Search settings'}).fill('observe');
  await expect(drawer.getByText('Signal engine mode')).toBeVisible();
  expect(seen.filter(p => p.endsWith('/api/orchestrator/settings-overview')).length).toBeGreaterThanOrEqual(1);
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveAttribute('data-open', 'false');
  await page.locator('[data-kpi="kiteuse"]').click();
  await expect(drawer.getByTestId('kite-usage')).toHaveAttribute('data-status', 'NEAR_LIMIT');
  await expect(drawer.getByTestId('kite-usage')).toContainText('Quotes');
});

for (const [view, tab] of [['checks', 'Checks'], ['settings', 'Kite'], ['jobs', 'Jobs']] as const) {
  test(`T-1403 System › ${tab} is the template with the tab in the header, one scroll owner, no shift`, async ({page}) => {
    await open(page, `/system?view=${view}`);
    await expect(page.locator(`main[data-system-view="${view}"] .ui-page`)).toBeVisible({timeout: 30_000});
    await expect(page.getByTestId('page-tabs').getByRole('link', {name: tab, exact: true})).toHaveAttribute('aria-current', 'page');
    await expect(page.getByRole('navigation', {name: 'System views'})).toHaveCount(0);
    const f = await screenFacts(page);
    expect(f.scroll, 'the page itself does not scroll; the tab body does').toBe(false);
  });
}

test('T-1403 System › Accounts stays reachable from the Kite tab', async ({page}) => {
  await open(page, '/system?view=settings');
  await page.getByRole('link', {name: /Broker accounts and imports/}).first().click();
  await expect(page).toHaveURL(/view=accounts/);
  await expect(page.locator('main[data-system-view="accounts"]')).toBeVisible();
});

test('Settings › safe system defaults are explained without internal mode jargon', async ({page}) => {
  await open(page, '/system?view=settings');
  await page.getByRole('navigation', {name: 'Settings sections'}).getByRole('button', {name: 'Status and broker accounts'}).click();
  await page.getByRole('button', {name: 'Learn OFF'}).click();
  const explanation = page.locator('section[aria-labelledby="sys-h"] p').first();
  await expect(explanation).toContainText('Signals are recorded for review only');
  await expect(explanation).not.toContainText(/SHADOW|watch-only engine/);
});
