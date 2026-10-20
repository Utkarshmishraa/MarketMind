import {test, expect} from './support/test';

const NOW = '2026-10-19T09:30:00+05:30';
const QUOTE = '2026-10-19T09:29:58+05:30';

test('a slow Dashboard index refresh does not overlap and the next poll recovers after failure', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: new Date(NOW)});

  let count = 0;
  let releaseFirst!: () => void;
  const firstResponse = new Promise<void>(resolve => { releaseFirst = resolve; });
  await page.route('**/mia-backend/orchestrator/api/market/indices', async route => {
    // The shell's status strip also reads this endpoint (through backendFetch, which tags x-client-page). Keep that
    // independent mocked read immediate and measure only Dashboard's own direct index refresh below.
    if (route.request().headers()['x-client-page']) {
      await route.fulfill({json: {source: 'SIMULATED', indices: [{symbol: 'NIFTY', last: 25184.3,
        change: 104.7, percent_change: .42, low: 25061, high: 25201, previous_close: 25079.6,
        open: 25090, timestamp: QUOTE}]}});
      return;
    }
    count += 1;
    if (count === 1) {
      await firstResponse;
      await route.fulfill({status: 503, json: {detail: 'SIMULATED quote queue timeout'}});
      return;
    }
    await route.fulfill({json: {source: 'SIMULATED', indices: [{symbol: 'NIFTY', last: 25184.3,
      change: 104.7, percent_change: .42, low: 25061, high: 25201, previous_close: 25079.6,
      open: 25090, timestamp: QUOTE}]}});
  });

  await page.goto('/dashboard');
  await expect(page.getByTestId('dash-board')).toBeVisible();
  await expect.poll(() => count).toBe(1);

  // Hold for 6 s: longer than the session's 5 s cadence, shorter than the 8 s request timeout.
  // Old code launches a second request at 5 s; the guarded hook keeps this one in flight.
  await page.clock.runFor(6_000);
  expect(count, 'slow refresh must not create a concurrent quote backlog').toBe(1);

  releaseFirst();
  await expect(page.getByTestId('kite-age')).toContainText('SIMULATED quote queue timeout');
  await page.clock.runFor(4_000);
  await expect.poll(() => count).toBe(2);
  await expect(page.locator('[data-region="idx"]')).toContainText('25,184.30');
  expect(count).toBe(2);
});
