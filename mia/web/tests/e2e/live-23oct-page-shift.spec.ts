import {test, expect, type Page} from './support/test';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';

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

  test(`Backtest My strategies at ${w} px: opening a drawer never moves the page`, async ({page}) => {
    await page.setViewportSize({width: w, height: 768});
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.goto('/backtesting?tab=my-strategies');
    await expect(page.locator('.ui-grid > .ui-card').first()).toBeVisible({timeout: 40_000});
    await openEachDrawer(page, ['.ui-grid > .ui-card button.ui-card-title']);
  });

  test(`System › AI at ${w} px: opening a KPI or card drawer never moves the page`, async ({page}) => {
    await page.setViewportSize({width: w, height: 768});
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.route('**/api/operations/board', r => r.fulfill(json({...BOARD_AI_ON, computed_at: SHELL_NOW.toISOString()})));
    await page.route('**/ai/model', r => r.fulfill(json({state: 'loaded', models: [{name: 'qwen2.5:7b-instruct'}]})));
    await page.goto('/system?tab=ai');
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
    await openEachDrawer(page, ['.ui-kpi:not([data-kpi-hidden])', '.ui-grid > .ui-card button.ui-card-title']);
  });
}
