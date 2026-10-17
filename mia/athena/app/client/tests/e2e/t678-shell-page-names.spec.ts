import {test, expect} from './support/test';

const PAGE_NAMES = [
  ['/personal-trades', 'Personal trades', 'Trades'], ['/market-insight', 'Market insight', 'Market insight'], ['/chart', 'Live chart', 'Charts'],
  ['/news', 'Market news', 'News'], ['/portfolio', 'Portfolio', 'Portfolio'], ['/backtesting', 'Research lab', 'Backtest'],
  ['/session', 'Session and checks', 'System Check'], ['/settings', 'Settings', 'Settings'], ['/system', 'System', 'System'], ['/batches', 'Batch jobs', 'Batch jobs'],
  ['/development', 'Development board', 'Development board'], ['/insight', 'Market insight', 'Market insight'],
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
    if (await tab.count()) await expect(tab).toBeVisible();
    else await expect(secondary).toBeVisible();
    if (route === '/market-insight' || route === '/insight') await expect(tab).toHaveText('Insight');
    else if (await tab.count()) await expect(tab).toHaveText(label);
    else await expect(secondary).toHaveText(label);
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
  await page.getByRole('button', {name: 'Open page menu'}).click();
  const menu = page.getByRole('dialog', {name: 'Pages'});
  await expect(menu.getByRole('link', {name: 'Trades', exact: true})).toHaveText('Trades');
  await expect(menu.getByRole('link', {name: 'Market insight', exact: true})).toHaveText('Market insight');
});
