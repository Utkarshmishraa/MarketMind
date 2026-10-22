import {test, expect} from './support/test';

const PAGE_NAMES = [
  ['/personal-trades', 'Trades', 'Trades'], ['/market-insight', 'Insight', 'Insight'], ['/chart', 'Charts', 'Charts'],
  ['/ai', 'AI', 'AI'], ['/ai/news', 'News', 'News'], ['/portfolio', 'Portfolio', 'Portfolio'], ['/backtesting', 'Backtest', 'Backtest'],
  ['/system', 'System', 'System'],
  ['/development', 'Development board', 'Development board'], ['/insight', 'Insight', 'Insight'],
  ['/orchestrator', 'Desk', 'Desk'],
] as const;

test.beforeEach(async ({page}) => {
  await page.route('**/api/**', async route => {
    if (!['GET', 'HEAD', 'OPTIONS'].includes(route.request().method())) {
      await route.fulfill({status: 409, contentType: 'application/json', body: '{"detail":"Mocked read-only page-name check"}'});
      return;
    }
    await route.fulfill({status: 200, contentType: 'application/json', body: '{}'});
  });
});

for (const [route, title, label] of PAGE_NAMES) {
  test(`page ${route} keeps its title and uses the requested navigation label`, async ({page}) => {
    await page.setViewportSize({width: 1536, height: 730});
    const response = await page.goto(route, {waitUntil: 'domcontentloaded'});
    expect(response?.status(), `${route} document response`).toBeLessThan(400);
    await expect(page).toHaveTitle(`${title} · MarketMind`);
    const tabs = page.getByRole('navigation', {name: 'Page tabs'});
    const footer = page.getByRole('navigation', {name: 'Other pages'});
    const tab = tabs.getByRole('link', {name: label, exact: true});
    const secondary = footer.getByRole('link', {name: label, exact: true});
    // count() does not wait: decide tab vs footer only after the tab bar has rendered (gate 13063884 raced on /development)
    await expect(tabs.getByRole('link').first()).toBeVisible();
    // RECURRING (gate efbebb37, 18 Oct): root cause = the shell renders before it knows it runs on this PC (local null),
    // so Development board sits in the footer for one render and then moves to the tabs; decide only once that is known
    await expect(page.locator('[data-shell="app"]')).not.toHaveAttribute('data-local', 'unknown');
    if (await tab.count()) await expect(tab).toBeVisible();
    else await expect(secondary).toBeVisible();
    if (route === '/market-insight' || route === '/insight') await expect(tab).toHaveText('Insight');
    else if (await tab.count()) await expect(tab).toHaveText(label === 'Development board' ? 'Dev board' : label);   // T-1141: short tab text, full name as its label
    else await expect(secondary).toHaveText(label);
  });
}

for (const retiredRoute of ['/session', '/settings', '/batches', '/audit', '/ledger-maintenance'] as const) {
  test(`${retiredRoute} redirects to the one System page`, async ({page}) => {
    await page.setViewportSize({width: 1536, height: 730});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await page.route('**/api/**', route => route.fulfill({status: 200, contentType: 'application/json', body: '{}'}));
    await page.goto(retiredRoute);
    await expect(page).toHaveURL(/\/system\/?$/);
    await expect(page).toHaveTitle('System · MarketMind');
    await expect(page.locator('[data-system-page]')).toBeVisible();
  });
}

test('secondary Portfolio link stays in the footer instead of the page tabs', async ({page}) => {
  await page.setViewportSize({width: 1536, height: 730});
  await page.goto('/portfolio', {waitUntil: 'domcontentloaded'});
  await expect(page).toHaveTitle('Portfolio · MarketMind');
  await expect(page.getByRole('navigation', {name: 'Page tabs'}).getByRole('link', {name: 'Portfolio'})).toHaveCount(0);
  await expect(page.getByRole('navigation', {name: 'Other pages'}).getByRole('link', {name: 'Portfolio', exact: true})).toBeVisible();
});

test('phone navigation uses a compact menu with the full Insight name', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.goto('/personal-trades', {waitUntil: 'domcontentloaded'});
  await expect(page.locator('time[data-chip="clock"]')).toHaveText(/\d{2}:\d{2}/);
  await page.getByRole('button', {name: 'Open page menu'}).click();
  const menu = page.getByRole('dialog', {name: 'Pages'});
  await expect(menu.getByRole('link', {name: 'Trades', exact: true})).toHaveText('Trades');
  await expect(menu.getByRole('link', {name: 'Insight', exact: true})).toHaveText('Insight');
});
