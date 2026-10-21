import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const NOW = new Date('2026-10-19T09:40:00+05:30');

async function mockIndexChart(page: Page) {
  const origin = new URL(BASE_URL).origin;
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === origin && !url.pathname.startsWith('/mia-backend/') && !url.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    if (url.pathname.endsWith('/zerodha/candles/history')) {
      return route.fulfill(json({symbol: 'NIFTY 50', source: 'fixture', is_index: true, candles: [
        {time: 1792388700, open: 25100, high: 25110, low: 25090, close: 25105, volume: 0},
      ], has_more: false}));
    }
    return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'T-1101 fixture: not mocked'})});
  });
}

test('T-1101 index VWAP and Volume chips give one-line reason without repeated paragraph', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockIndexChart(page);
  await page.goto('/chart');

  await page.getByTestId('live-chart-indicators-menu').locator('summary').click();   // T-1142: indicators open from the toolbar
  const indicators = page.getByRole('region', {name: 'Indicators closed candles only'});
  await expect(indicators).toBeVisible();
  for (const id of ['vwap', 'volume']) {
    const chip = indicators.locator(`[data-ind="${id}"]`);
    await expect(chip).toHaveAttribute('aria-disabled', 'true');
    await expect(chip).toHaveAttribute('title', 'indices have no traded volume');
  }
  await expect(indicators.locator('[data-ind-reason]')).toHaveCount(0);
});
