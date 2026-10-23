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
    // The shell strip and Dashboard share one React Query entry; count their single combined read.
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
  await expect(page.locator('main[data-page="dashboard"][data-phase]')).toBeVisible();
  await expect.poll(() => count).toBe(1);

  // Hold for 6 s, shorter than the 8 s request timeout: no second request while one is in flight. T-1399: the one app-wide
  // poll is the shell's (15 s in session, T-1394 section 2.1); the Dashboard reads its copy and schedules no timer.
  await page.clock.runFor(6_000);
  expect(count, 'slow refresh must not create a concurrent quote backlog').toBe(1);

  releaseFirst();
  // T-1399: the index read state is shown once, in the Market & status panel
  await expect(page.getByTestId('market-warn')).toHaveAttribute('title', /SIMULATED quote queue timeout/);
  await page.clock.runFor(15_000);
  await expect.poll(() => count).toBe(2);
  await expect(page.getByTestId('market-panel').locator('tr[data-index="NIFTY 50"]')).toContainText('25,184.30');
  expect(count).toBe(2);
});
