import {test, expect} from './support/test';
import * as F from '../market-insight-fixtures.js';

test('Options spot uses the selected index quote timestamp, not an unstamped envelope', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await page.route('**/api/market-insight/context*', route => route.fulfill({json: F.CONTEXT_CONFIG}));
  await page.route('**/api/market-insight/market/session*', route => route.fulfill({json: F.OPEN}));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill({json: {
    ...F.INDICES, indices: F.INDICES.indices.map(row => ({...row, timestamp: new Date(Date.parse(F.NOW) - 8000).toISOString()})),
  }}));
  await page.goto('/market-insight');
  await expect(page.locator('[data-card="spot"] [data-fresh]')).toContainText('8 s');
  await expect(page.locator('[data-card="spot"]')).not.toContainText('time not reported');
});

for (const stamped of [true, false]) {
  test(`holding price ${stamped ? 'shows its source age' : 'distinguishes snapshot-read age from unknown quote time'}`, async ({page}) => {
    const now = Date.parse('2026-10-22T06:32:00Z');
    await page.clock.setFixedTime(new Date(now));
    await page.route('**/broker/kite/status', route => route.fulfill({json: {connected: true}}));
    await page.route('**/zerodha/holdings/manual', route => route.fulfill({json: {rows: [], count: 0, rupees: true}}));
    await page.route('**/zerodha/holdings?*', route => route.fulfill({json: [
      {symbol: 'SHIPWAVES', quantity: 10, avgPrice: 20, ltp: 21, pnl: 10,
        ...(stamped ? {priceAt: new Date(now - 8000).toISOString()} : {})},
    ], headers: {'X-Holdings-Synced-At': new Date(now - 12000).toISOString()}}));
    await page.goto('/portfolio');
    const row = page.getByTestId('kite-holding-tile').filter({hasText: 'SHIPWAVES'});
    await expect(row.getByTestId('quote-age')).toHaveText(stamped ? '8 s old' : 'Quote time unavailable · snapshot read 12 s ago');
  });
}
