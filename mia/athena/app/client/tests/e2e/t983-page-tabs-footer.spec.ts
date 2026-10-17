import {test, expect} from './support/test';

const FIXED_NOW = new Date('2026-10-19T10:00:00+05:30');
const ROUTES = [
  '/', '/dashboard', '/personal-trades', '/market-insight', '/chart', '/news', '/portfolio',
  '/session', '/settings', '/system', '/batches', '/development', '/insight', '/audit',
  '/backtesting', '/ledger-maintenance', '/kite-callback', '/orchestrator',
];
const ROUTE_GROUPS = [ROUTES.slice(0, 6), ROUTES.slice(6, 12), ROUTES.slice(12)];

async function useFixtures(page: import('@playwright/test').Page) {
  await page.clock.setFixedTime(FIXED_NOW);
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url());
    const fixture = url.pathname === '/api/data-sources'
      ? {selection: {indices: 'SIMULATED'}}
      : url.pathname === '/api/broker/kite/status'
        ? {connected: false, tokenExpired: false, tokenUnverified: false, hasCredentials: false}
        : {mode: 'SIMULATED', status: 'UNKNOWN', items: [], checks: [], symbols: [], alerts: []};
    return route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(fixture),
  });
  });
}

test('desktop navigation has nine page tabs and the clock, with no More dropdown at 1366 or 1673', async ({page}) => {
  await useFixtures(page);
  const expectedTabs = [
    ['Dashboard', 'Dashboard'], ['Desk', 'Desk'], ['Trades', 'Trades'], ['Market insight', 'Insight'],
    ['Charts', 'Charts'], ['News', 'News'], ['Backtest', 'Backtest'], ['System', 'System'], ['Development board', 'Development board'],
  ];
  for (const width of [1280, 1366, 1673]) {
    await page.setViewportSize({width, height: 900});
    await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
    const tabs = page.getByRole('navigation', {name: 'Page tabs'});
    await expect(tabs).toBeVisible();
    const headerClock = page.locator('[data-shell="v2"] > header [data-chip="clock"]');
    await expect(headerClock).toContainText('10:00:00 IST');
    await expect(page.locator('[data-shell="v2"] > footer [data-chip="clock"]')).toHaveCount(0);
    await expect(tabs.locator('a')).toHaveCount(9);
    for (const [name, visibleText] of expectedTabs) {
      const tab = tabs.getByRole('link', {name, exact: true});
      await expect(tab).toBeVisible();
      await expect(tab).toHaveText(visibleText);
    }
    await expect(tabs.getByRole('button', {name: /More/})).toHaveCount(0);
    await expect.poll(() => tabs.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const footer = page.locator('[data-shell="v2"] > footer');
    await expect.poll(() => footer.evaluate((el) => el.getBoundingClientRect().height)).toBeLessThanOrEqual(60);
    const [statusRect, secondaryRect] = await Promise.all([
      footer.locator('[data-testid="shell-strip"]').evaluate((el) => {
        const rect = el.getBoundingClientRect();
        return {top: rect.top, bottom: rect.bottom};
      }),
      footer.locator('nav[aria-label="Other pages"]').evaluate((el) => {
        const rect = el.getBoundingClientRect();
        return {top: rect.top, bottom: rect.bottom};
      }),
    ]);
    expect(Math.min(statusRect.bottom, secondaryRect.bottom) - Math.max(statusRect.top, secondaryRect.top),
      'status and secondary links share one footer line').toBeGreaterThan(0);
  }
});

for (const [groupIndex, routes] of ROUTE_GROUPS.entries()) test(`footer is present on client pages ${groupIndex + 1}`, async ({page}) => {
  await useFixtures(page);
  await page.setViewportSize({width: 1366, height: 768});
  for (const [index, route] of routes.entries()) {
    const response = await page.goto(route, {waitUntil: 'domcontentloaded'});
    expect(response?.status(), `${route} document response`).toBeLessThan(400);
    const footer = page.locator('[data-shell="v2"] > footer');
    await expect(footer, route).toBeVisible();
    const status = footer.getByRole('region', {name: 'Status'});
    await expect(status, `${route}: status is in the footer`).toBeVisible();
    for (const chip of ['kite', 'mode']) {
      await expect(status.locator(`[data-chip="${chip}"]`), `${route}: ${chip} status`).toBeVisible();
    }
    if (groupIndex === 0 && index === 0) {
      await expect(status.locator('[data-chip="data"]'), `${route}: mocked data-source status`).toBeVisible();
    }
    for (const control of ['sound', 'learn', 'tour', 'help']) {
      await expect(footer.locator(`[data-control="${control}"]`), `${route}: ${control} control`).toBeVisible();
    }
    await expect(footer.getByTestId('marketmind-version'), `${route}: version is in the footer`).toBeVisible();
    await expect(footer.getByRole('navigation', {name: 'Other pages'}), `${route}: secondary links are in the footer`).toBeVisible();
  }
  if (groupIndex !== 0) return;
  const sound = page.locator('[data-shell="v2"] > footer [data-control="sound"]');
  await expect(sound).toHaveAttribute('data-live', 'true');
  await sound.click();
  await expect(sound).toHaveAttribute('data-sound', 'on');
  await sound.click();
  await expect(sound).toHaveAttribute('data-sound', 'off');
  await expect(sound).toHaveAccessibleName('Sound off');
});

test('phone uses a compact page menu and keeps the footer visible', async ({page}) => {
  await useFixtures(page);
  await page.setViewportSize({width: 390, height: 844});
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  await expect(page).toHaveTitle('Dashboard · MarketMind');
  await expect(page.locator('[data-shell="v2"] > footer')).toBeVisible();
  await expect(page.locator('[data-shell="v2"] > header [data-chip="clock"]')).toContainText('10:00:00 IST');
  await expect(page.locator('[data-shell="v2"] > footer [data-chip="clock"]')).toHaveCount(0);
  const menu = page.getByRole('button', {name: 'Open page menu'});
  await expect(menu).toBeVisible();
  await expect(page.locator('[data-shell="v2"] > footer [data-control="sound"]')).toHaveAttribute('data-live', 'true');
  await menu.click();
  const dialog = page.getByRole('dialog', {name: 'Pages'});
  await expect(dialog.getByRole('link', {name: 'Trades', exact: true})).toBeVisible();
  await expect(dialog.getByRole('link', {name: 'Market insight', exact: true})).toBeVisible();
});
