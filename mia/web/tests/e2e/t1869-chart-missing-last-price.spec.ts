import {test, expect} from './support/test';
import {AT, mockBackends} from './support/chart-fixtures';

test('T-1869 Charts explains a missing last price without its status code', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({symbol: 'NIFTY26O1325200CE', source: 'fixture', is_index: false, candles: [], levels: {}}),
  }));
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();

  const lastPrice = page.getByTestId('live-chart-last-price');
  await expect(lastPrice).toBeVisible({timeout: 60_000});
  await expect(lastPrice).toContainText('Last price is not available');
  await expect(lastPrice).not.toContainText('UNAVAILABLE');
});
