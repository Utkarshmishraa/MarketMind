import {test, expect, type Page} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {NOW, mockTrades} from './support/trades-fixtures';

// T-1655 (from T-1648: page JS over its budget): code a page does not show is not downloaded with it. SIMULATED backends,
// fixed clock. Each case reads the JavaScript the page itself fetched (the app's own scripts, not a framed page's) and looks
// for a string only that code holds. Fails on the old app: /orchestrator shipped the React Desk with the framed Desk, and
// every page shipped the Contract quick view's drawer, chart and reads before any quick view was opened.

/** The app's own scripts fetched by the page so far (main frame only), as text. */
function scriptsOf(page: Page) {
  const bodies: Promise<string>[] = [];
  page.on('response', response => {
    const request = response.request();
    if (request.resourceType() === 'script' && request.frame() === page.mainFrame() && response.ok()) bodies.push(response.text().catch(() => ''));
  });
  return {has: async (marker: string) => (await Promise.all(bodies)).some(text => text.includes(marker))};
}

test('T-1655 /orchestrator: the framed Desk visit does not download the React Desk; ?desk=new does', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  const scripts = scriptsOf(page);
  await page.goto('/orchestrator');
  await expect(page.getByTestId('orchestrator-frame-page')).toBeVisible();
  await page.waitForLoadState('load');
  expect(await scripts.has('react-desk'), 'the React Desk code came with the framed Desk').toBe(false);

  await page.goto('/orchestrator?desk=new');
  await expect(page.locator('[data-desk="new"]')).toBeVisible();
  await expect.poll(() => scripts.has('react-desk'), {timeout: 20_000}).toBe(true);
  await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 20_000});
});

test('T-1655 the Contract quick view downloads its drawer code when it opens, not with the page', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await mockTrades(page);
  await page.route('**/zerodha/candles/history*', r => r.fulfill({json: {source: 'kite (SIMULATED)', candles: []}}));
  await page.route('**/api/orchestrator/ideas*', r => r.fulfill({json: {ideas: []}}));
  const scripts = scriptsOf(page);
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.waitForLoadState('load');
  expect(await scripts.has('quick-view-ltp-source'), 'the quick view drawer code came with the page').toBe(false);

  await page.getByTestId('trade-row').first().locator('[data-quick-view="name"]').click();
  const drawer = page.locator('.ui-drawer[data-drawer="quick-view"]');
  await expect(drawer.getByTestId('quick-view-ltp-source')).toBeVisible({timeout: 20_000});
  expect(await scripts.has('quick-view-ltp-source')).toBe(true);
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await expect(page.getByTestId('trade-row').first()).toBeFocused();
});
