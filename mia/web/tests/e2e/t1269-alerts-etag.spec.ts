import {test, expect} from './support/test';
import {openAlerts} from './support/shell-fixtures';
import {mockBackends, MONITOR, AT} from './support/dashboard-fixtures';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

test('shell revalidates the compact alerts view while Dashboard keeps its full monitor read', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: new Date(AT)});
  await mockBackends(page);
  const monitor = {...MONITOR,
    alerts: [{event_id: 'T1269-STOP', event_type: 'STOP_HIT', tier: 'critical', event_at: '2026-10-08T11:41:55+05:30',
      position_id: 'P1', tradingsymbol: 'BANKNIFTY 56500 PE (fixture)'}],
    active: [{position_id: 'P1', tradingsymbol: 'BANKNIFTY 56500 PE (fixture)', current_stop: 100, ltp: 90}],
  };
  let compactCount = 0;
  const compactRequests: Array<{url: string; etag: string | undefined}> = [];
  const fullRequests: string[] = [];
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', async route => {
    const requestUrl = new URL(route.request().url());
    if (requestUrl.searchParams.get('view') !== 'alerts') {
      fullRequests.push(route.request().url());
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(monitor)});
    }
    compactRequests.push({url: route.request().url(), etag: route.request().headers()['if-none-match']});
    compactCount += 1;
    if (compactCount > 1) return route.fulfill({status: 304, headers: {ETag: '"alerts-fixture-v1"'}});
    return route.fulfill({status: 200, contentType: 'application/json', headers: {ETag: '"alerts-fixture-v1"'},
      body: JSON.stringify({...monitor, view: 'alerts'})});
  });
  const pageErrors: string[] = [];
  page.on('pageerror', error => pageErrors.push(error.message));

  // T-1399: the alert shows as an item in the one Alert box (rail), which links to its card on the Desk
  const item = page.getByTestId('alert-box').locator('[data-alert="T1269-STOP"]');
  await page.goto('/dashboard');
  await openAlerts(page);   // T-2116: the alerts rail is closed on load; the header's alert icon opens it
  await page.clock.runFor(2_000);
  // T-1827: the first reads land when the route handlers run, not when runFor returns; count them by polling the route
  // counters (a busy machine failed the old immediate count at 0), never by sleeping.
  await expect.poll(() => fullRequests.length).toBeGreaterThan(0);
  await expect.poll(() => compactRequests.length).toBeGreaterThan(0);
  expect(pageErrors).toEqual([]);
  await expect(item).toContainText('BANKNIFTY 56500 PE (fixture)');
  await expect.poll(() => fullRequests.length).toBe(1);
  await expect.poll(() => compactRequests.length).toBe(1);
  expect(new URL(fullRequests[0]).searchParams.get('view')).toBeNull();
  expect(new URL(compactRequests[0].url).searchParams.get('view')).toBe('alerts');
  expect(compactRequests[0].etag).toBeUndefined();
  await expect(item.getByRole('link', {name: 'Open on Desk'})).toHaveAttribute('href', '/orchestrator?focus=T1269-STOP');

  await page.clock.runFor(16_000);
  await expect.poll(() => compactRequests.length).toBe(2);
  expect(compactRequests[1].etag).toBe('"alerts-fixture-v1"');
  await expect(item).toContainText('BANKNIFTY 56500 PE (fixture)');
  await expect.poll(() => fullRequests.length).toBeGreaterThanOrEqual(2); // its query keeps polling independently of the global 304 cycle
  expect(fullRequests.every(url => new URL(url).searchParams.get('view') === null)).toBe(true);
  await expect(item.getByRole('link', {name: 'Open on Desk'})).toHaveAttribute('href', '/orchestrator?focus=T1269-STOP');
});
