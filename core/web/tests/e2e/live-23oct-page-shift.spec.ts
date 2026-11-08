import {test, expect, type Page} from './support/test';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import {routeBacktestView} from './support/backtest-view-fixture';

// Live finding on production f314c097 (23 Oct 2026): the whole page moved sideways when a drawer opened on Dashboard,
// Backtest and AI. Root cause: the page box (.ui-page) was overflow: hidden, which is still a scroll container; the drawer
// slides in from the right and focus moves into it while it is still partly off the box, so the browser scrolled the page
// box sideways to show the focused button, and it stayed scrolled after the drawer closed. Fix in the shared layout:
// the page box clips (overflow: clip, not scrollable) and the drawer moves focus with preventScroll.
// The owner's browser animates (no reduced motion) and shows scrollbars, so this spec does too. SIMULATED backends,
// fixed clock, the owner's narrow window (851 px) and the laptop size.
test.use({contextOptions: {reducedMotion: 'no-preference'}, launchOptions: {ignoreDefaultArgs: ['--hide-scrollbars']}});
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

const place = (page: Page) => page.evaluate(() => {
  const grid = document.querySelector('.ui-grid')!.getBoundingClientRect();
  const page = document.querySelector('.ui-page') as HTMLElement;
  return {left: Math.round(grid.left), width: Math.round(grid.width), scrolled: page.scrollLeft, docScroll: scrollX};
});

/** Opens the drawer of each of the first `max` visible openers matching each selector, one at a time. */
async function openEachDrawer(page: Page, selectors: string[], max = 3) {
  const before = await place(page);
  const openers: string[] = [];
  for (const sel of selectors) {
    const n = Math.min(max, await page.locator(`${sel} >> visible=true`).count());
    for (let i = 0; i < n; i++) openers.push(`${sel} >> visible=true >> nth=${i}`);
  }
  expect(openers.length, 'drawer openers found').toBeGreaterThan(0);
  for (const opener of openers) {
    await page.locator(opener).click();
    await expect(page.locator('.ui-drawer[data-open="true"]')).toBeVisible();
    // wait for the drawer's slide to finish (the shift happened during it); no fixed sleep
    await page.locator('.ui-drawer[data-open="true"]').evaluate(el => Promise.all(el.getAnimations().map(a => a.finished)));
    expect(await place(page), `page did not move with ${opener} open`).toEqual(before);
    await page.keyboard.press('Escape');
    await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
    expect(await place(page), `page did not move after ${opener} closed`).toEqual(before);
  }
}

for (const w of [851, 1366]) {
  test(`Dashboard at ${w} px: opening and closing card drawers never moves the page`, async ({page}) => {
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/dashboard');
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
    await openEachDrawer(page, ['.ui-grid > .ui-card button.ui-card-title', '.ui-kpi:not([data-kpi-hidden])'], 4);
  });

  // T-2428: Backtest's drawers are now the Idea family rows (T-2491); My strategies has one plain card (no drawer, T-2483)
  test(`Backtest Idea families at ${w} px: opening a family drawer never moves the page`, async ({page}) => {
    await page.setViewportSize({width: w, height: 768});
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
    const fam = (family: string, side: string, expectancy: number) => ({family, side, trades: 4000, expectancy_rs: expectancy, t1_rate: 0.45,
      from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED', examples: {wins: [], losses: []}});
    await routeBacktestView(page, {state: 'OK', config_version: 'e19781d65813',
      run: {run_id: 'r1', started_at: iso(16 * 3600_000), finished_at: iso(15 * 3600_000), status: 'COMPLETE'},
      freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21', message: 'current'}, basis: 'Replay data, not live results.',
      families: [fam('INTRADAY_BREAKDOWN', 'PE', -390), fam('OPENING_RANGE_BREAKOUT', 'CE', 120), fam('VWAP_RECLAIM', 'CE', 40)]});
    await page.goto('/backtesting');
    await expect(page.getByTestId('backtest-family-row').first()).toBeVisible({timeout: 40_000});
    await openEachDrawer(page, ['[data-testid="backtest-family-row"]']);
  });

  test(`System › AI at ${w} px: opening a KPI or card drawer never moves the page`, async ({page}) => {
    await page.setViewportSize({width: w, height: 768});
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.route('**/api/ideas/operations/board', r => r.fulfill(json({...BOARD_AI_ON, computed_at: SHELL_NOW.toISOString()})));
    await page.route('**/ai/model', r => r.fulfill(json({state: 'loaded', models: [{name: 'qwen2.5:7b-instruct'}]})));
    await page.goto('/system?tab=ai');
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
    await openEachDrawer(page, ['.ui-kpi:not([data-kpi-hidden])', '.ui-grid > .ui-card button.ui-card-title']);
  });
}
