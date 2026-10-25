import {test, expect} from './support/test';

// SIMULATED history only. Browser timers are advanced explicitly, never slept.
for (const mode of ['backoff', 'Retry button', 'exhausted backoff']) {
  const manual = mode === 'Retry button';
  test(`T-797 chart recovers after a history failure (${mode})`, async ({page}) => {
    await page.clock.install({time: new Date('2026-10-15T07:00:00Z')});
    await page.clock.pauseAt(new Date('2026-10-15T07:00:00Z'));
    let reads = 0;
    let olderReads = 0;
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      const p = url.pathname;
      if (!p.includes('/mia-backend/') && !p.startsWith('/api/')) return route.continue();
      if (p.endsWith('/candles/history')) {
        if (url.searchParams.has('before')) {
          olderReads++;
          return route.fulfill({json: {source: 'SIMULATED', symbol: 'NIFTY', candles: []}});
        }
        reads++;
        return reads <= (mode === 'exhausted backoff' ? 4 : 1) ? route.fulfill({status: 500, json: {detail: 'HTTP 500'}})
          : route.fulfill({json: {source: 'SIMULATED', symbol: 'NIFTY', candles: [
            {time: Date.parse('2026-10-15T06:55:00Z') / 1000, open: 23000, high: 23010, low: 22990, close: 23005, volume: 1000}
          ]}});
      }
      if (p.endsWith('/personal/positions')) return route.fulfill({json: {items: []}});
      if (p.endsWith('/kite/status')) return route.fulfill({json: {connected: true, hasCredentials: true}});
      return route.fulfill({json: {items: [], ideas: [], settings: []}});
    });
    await page.goto('/chart');
    // T-1877: the chart workspace loads lazily and React reveals the resolved Suspense boundary on a timer, so the paused
    // clock is stepped until the canvas mounts (the history read only starts once the chart exists).
    await expect.poll(async () => { await page.clock.runFor(100); return page.getByTestId('live-chart-canvas').count(); }).toBe(1);
    const banner = page.getByTestId('live-chart-empty');
    await expect(banner).toContainText('HTTP 500 · retrying in 5 s');
    await expect(banner.getByRole('button', {name: 'Retry', exact: true})).toBeVisible();
    if (manual) await banner.getByRole('button', {name: 'Retry', exact: true}).click();
    else {
      await page.clock.runFor(4000);
      await expect(banner).toContainText('retrying in 1 s');
      expect(reads).toBe(1);
      await page.clock.runFor(1000);
    }
    if (mode === 'exhausted backoff') {
      for (const [seconds, count] of [[10, 2], [20, 3], [60, 4]]) {
        await expect(banner).toContainText(`retrying in ${seconds} s`);
        expect(reads).toBe(count);
        await page.clock.runFor((seconds - 1) * 1000);
        expect(reads).toBe(count);
        await page.clock.runFor(1000);
      }
    }
    await expect(banner).toHaveCount(0);
    expect(reads).toBe(mode === 'exhausted backoff' ? 5 : 2);
    expect(olderReads).toBe(1);
  });
}
