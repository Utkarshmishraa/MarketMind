import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

const FIXED_NOW = new Date('2026-10-08T11:41:58+05:30');

async function mockSystemData(page: import('@playwright/test').Page) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/system/links')) {
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items: [
        {name: 'Market feed', group: 'Market data', status: 'UP', ms: 18, description: 'Latest fixture observation', url: 'http://127.0.0.1:8000/health'},
        {name: 'MarketMind server API', group: 'Market data', status: 'UP', ms: 12, description: 'Fixture service', url: 'http://127.0.0.1:8000/health'},
        {name: 'Nightly jobs', group: 'Operations', status: 'DEGRADED', ms: 34, description: 'One result needs attention', url: 'http://127.0.0.1:8000/health'},
      ], observed_at: '2026-10-08T06:10:00Z'})});
    }
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) {
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
        observed_at: '2026-10-08T06:10:00Z', alerts: [{kind: 'BACKTEST_RESULTS_STALE', severity: 'WARNING',
          summary: 'Backtest results are from 7 Oct 2026', message: 'Fixture backtest results are from 7 Oct 2026.'}],
        jobs: [],
      })});
    }
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) {
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({settings: [
        {key: 'MARKET_DATA_MODE', value: 'SIMULATED', group: 'Market data', updated_at: '2026-10-08T06:10:00Z'},
        {key: 'DESK_SOUND', value: 'OFF', group: 'Desk', updated_at: '2026-10-08T06:10:00Z'},
        {key: 'KITE_API_SECRET', value: 'fixture-secret-must-not-render', secret: true, secret_set: true, group: 'Connection'},
      ]})});
    }
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'})});
  });
}

for (const [width, height] of [[390, 844], [720, 1024], [1366, 768], [1673, 908]] as const) {
  test(`T-985 one System page replaces the separate system routes at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    await mockSystemData(page);
    await page.goto('/system');

    const system = page.locator('[data-system-page]');
    await expect(system).toBeVisible();
    const health = system.locator('[data-system-section="health"]');
    const services = system.locator('[data-system-section="jobs"]');
    const settings = system.locator('[data-system-section="settings"]');
    await expect(health.getByRole('heading', {name: 'Health and readiness'})).toBeVisible();
    await expect(services.getByRole('heading', {name: 'Nightly jobs and research scans'})).toBeVisible();   // T-1286
    await expect(settings.getByRole('heading', {name: 'Settings'})).toBeVisible();

    await expect(services, 'T-1022: sections start open').toHaveAttribute('open', '');
    // T-1286: the service probe list became the operations-board cards (Platform operations, GET /api/operations/board)
    await expect(system.getByRole('heading', {name: 'Platform operations'})).toBeVisible();
    await expect(services.getByText('Backtest results are from 7 Oct 2026')).toBeVisible();
    await expect(settings, 'T-1022: sections start open').toHaveAttribute('open', '');
    await expect(settings.getByRole('searchbox', {name: 'Search settings'})).toBeVisible();
    await settings.getByRole('searchbox', {name: 'Search settings'}).fill('SIMULATED');
    await expect(settings.getByText('SIMULATED', {exact: true})).toBeVisible();
    await expect(settings.getByText('DESK_SOUND')).toHaveCount(0);
    await settings.getByRole('searchbox', {name: 'Search settings'}).fill('KITE_API_SECRET');
    await expect(settings.getByText('set', {exact: true})).toBeVisible();
    await expect(settings.getByText('fixture-secret-must-not-render', {exact: true})).toHaveCount(0);

    for (const retiredPath of ['/session', '/settings', '/batches']) {
      await expect(page.locator(`nav a[href="${retiredPath}"]`), `${retiredPath} is no longer a navigation destination`).toHaveCount(0);
    }

    for (const oldPath of ['/settings', '/session', '/batches']) {
      await page.goto(oldPath);
      await expect(page).toHaveURL(/\/system\/?$/);
      await expect(page.locator('[data-system-page]')).toBeVisible();
    }

    const layout = await page.evaluate(() => ({
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: innerWidth,
      documentHeight: document.documentElement.scrollHeight,
      viewportHeight: innerHeight,
    }));
    expect(layout.documentWidth, 'System has no horizontal overflow').toBeLessThanOrEqual(layout.viewportWidth + 1);
    if (width >= 1280) expect(layout.documentHeight, 'System cards fit the desktop screen').toBeLessThanOrEqual(layout.viewportHeight + 1);
  });
}
