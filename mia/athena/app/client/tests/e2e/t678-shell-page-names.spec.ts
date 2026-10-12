import {test, expect} from './support/test';

const PAGE_NAMES = [
  ['/personal-trades', 'Personal trades', 'Trades'], ['/market-insight', 'Market insight', 'O/I Data'], ['/chart', 'Live chart', 'Charts'],
  ['/news', 'Market news', 'News'], ['/portfolio', 'Portfolio', 'Portfolio'], ['/backtesting', 'Research lab', 'Backtest'],
  ['/session', 'Session and checks', 'System Check'], ['/settings', 'Settings', 'Settings'], ['/system', 'System', 'System'], ['/batches', 'Batch jobs', 'Batch jobs'],
  ['/development', 'Development board', 'Development board'], ['/ux-designs', 'UX designs', 'UX designs'], ['/insight', 'Market insight', 'O/I Data'],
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
    const primary = page.getByRole('navigation', {name: 'Primary'});
    // The shell starts with every link in the bar, then measures its width in a
    // layout effect and moves overflow into More. Wait for that responsive
    // layout before sampling the tab; an immediate count can race the measure.
    const moreButton = primary.getByRole('button', {name: /More pages/});
    await expect(moreButton).toBeVisible();
    let tab = primary.getByRole('link', {name: label, exact: true});
    if (await tab.count() === 0) {
      await moreButton.click();
      tab = primary.getByRole('link', {name: label, exact: true});
    }
    await expect(tab).toBeVisible();
    await expect(tab).toHaveText(label);
  });
}

test('active portfolio tab is not clipped at the More boundary', async ({page}) => {
  await page.setViewportSize({width: 1536, height: 730});
  await page.goto('/portfolio', {waitUntil: 'domcontentloaded'});
  await expect(page).toHaveTitle('Portfolio · MarketMind');
  const primary = page.getByRole('navigation', {name: 'Primary'});
  const activeInBar = await primary.evaluate(nav => {
    const link = nav.querySelector('[data-shell-nav-list] a[aria-current="page"]');
    if (!link) return null;
    const list = link.closest('[data-shell-nav-list]');
    return list ? link.getBoundingClientRect().right - list.getBoundingClientRect().right : null;
  });
  if (activeInBar !== null) {
    expect(activeInBar).toBeLessThanOrEqual(0.5);
  } else {
    await primary.getByRole('button', {name: /More pages/}).click();
    await expect(primary.getByRole('link', {name: 'Portfolio', exact: true})).toBeVisible();
  }
});

test('phone navigation uses the requested Trades and O/I Data labels', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.goto('/personal-trades', {waitUntil: 'domcontentloaded'});
  const phone = page.getByRole('navigation', {name: 'Phone navigation'});
  await expect(phone.getByRole('link', {name: 'Trades', exact: true})).toHaveText('Trades');
  await page.goto('/market-insight', {waitUntil: 'domcontentloaded'});
  await expect(phone.getByRole('link', {name: 'O/I Data', exact: true})).toHaveText('O/I Data');
});
