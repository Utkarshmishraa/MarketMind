import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

test('T-724 Session reports the latest persisted chain snapshot age from the read-only Insight relay', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  const app = new URL(BASE_URL);
  let requestedDate: string | null = null;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app.origin && (url.pathname === '/session' || url.pathname === '/system' || url.pathname.startsWith('/_next/'))) return route.continue();
    if (url.pathname === '/api/market-insight/snapshots/status') {
      requestedDate = url.searchParams.get('date');
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({date: '2026-10-08', symbols: {
        NIFTY: {snapshots: 375, first: '2026-10-08T09:15:00+05:30', last: '2026-10-08T11:41:00+05:30'},
      }})});
    }
    if (url.pathname.endsWith('/session/today')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
      checked_at: '2026-10-08T11:41:50+05:30', checks: [{name: 'Services', status: 'PASS', detail: 'platform healthy, insight healthy'}],
    })});
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({jobs: [
      {job: 'minute_history', last_success_session: '2026-10-07', finished_at: '2026-10-07T20:10:00+05:30'},
    ]})});
    if (url.pathname.endsWith('/api/orchestrator/contract-facts')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
      ready_time_ist: '08:35', symbols: {
        NIFTY: {symbol: 'NIFTY', lot_size: 65, expiries: ['2026-10-13'], state: 'FRESH', kite_fetched_at: '2026-10-08T08:36:00+05:30'},
        BANKNIFTY: {symbol: 'BANKNIFTY', lot_size: 30, expiries: ['2026-10-27'], state: 'FRESH', kite_fetched_at: '2026-10-08T08:36:00+05:30'},
      }, config_drift: {},
    })});
    if (url.pathname.endsWith('/api/market/indices')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({indices: [
      {symbol: 'NIFTY', timestamp: '2026-10-08T11:41:55+05:30'},
    ]})});
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({mode: 'SIMULATED', items: [], checks: [], symbols: []})});
  });

  await page.goto('/system?view=checks');   // T-1072: the full checks tab
  const root = page.locator('[data-system-view="checks"]');
  await expect(root).toBeVisible();
  const dataCheck = root.locator('[data-check="data"]');
  await dataCheck.locator('details > summary').click();
  await expect(dataCheck).toContainText('Insight data service healthy · chain snapshot 58 s old');
  await expect(dataCheck).toContainText('captured 11:41:00; stale after 120 s');
  await expect(root.locator('[data-check="data"]')).toHaveAttribute('data-state', 'PASS');
  expect(requestedDate).toBe('2026-10-08');
});
