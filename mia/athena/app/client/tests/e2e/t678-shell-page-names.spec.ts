import {test, expect} from './support/test';

const PAGE_TAB_NAMES = [
  ['/personal-trades', 'Personal trades'], ['/market-insight', 'Market insight'], ['/chart', 'Live chart'],
  ['/news', 'Market news'], ['/portfolio', 'Portfolio'], ['/backtesting', 'Research lab'],
  ['/session', 'Session and checks'], ['/settings', 'Settings'], ['/system', 'System'], ['/batches', 'Batch jobs'],
  ['/development', 'Development board'], ['/ux-designs', 'UX designs'], ['/insight', 'Market insights'],
  ['/orchestrator', 'Desk'],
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

for (const [route, name] of PAGE_TAB_NAMES) {
  test(`page title and visible tab use the same name: ${route}`, async ({page}) => {
    await page.setViewportSize({width: 1536, height: 730});
    const response = await page.goto(route, {waitUntil: 'domcontentloaded'});
    expect(response?.status(), `${route} document response`).toBeLessThan(400);
    await expect(page).toHaveTitle(`${name} · MarketMind`);
    const primary = page.getByRole('navigation', {name: 'Primary'});
    // The shell starts with every link in the bar, then measures its width in a
    // layout effect and moves overflow into More. Wait for that responsive
    // layout before sampling the tab; an immediate count can race the measure.
    const moreButton = primary.getByRole('button', {name: /More pages/});
    await expect(moreButton).toBeVisible();
    let tab = primary.getByRole('link', {name, exact: true});
    if (await tab.count() === 0) {
      await moreButton.click();
      tab = primary.getByRole('link', {name, exact: true});
    }
    await expect(tab).toBeVisible();
    await expect(tab).toHaveText(name);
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

test('phone navigation uses the same Personal trades and Market insight names', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.goto('/personal-trades', {waitUntil: 'domcontentloaded'});
  const phone = page.getByRole('navigation', {name: 'Phone navigation'});
  await expect(phone.getByRole('link', {name: 'Personal trades', exact: true})).toHaveText('Personal trades');
  await page.goto('/market-insight', {waitUntil: 'domcontentloaded'});
  await expect(phone.getByRole('link', {name: 'Market insight', exact: true})).toHaveText('Market insight');
});
