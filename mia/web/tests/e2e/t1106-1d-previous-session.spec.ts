import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

// T-1106: at 09:40 the initial 1D response has only five current-session bars. A seven-day older page supplies Friday's
// candles; both sessions are plotted and EMA 20 is populated before the user pans. All candle data is SIMULATED.
const NOW = '2026-10-19T09:40:00+05:30';
const sec = (date: string, time: string) => Math.floor(Date.parse(`${date}T${time}+05:30`) / 1000);
function bars(date: string, from: string, to: string) {
  const out = [];
  for (let t = sec(date, from), i = 0; t <= sec(date, to); t += 300, i += 1) {
    const close = 23000 + i * 1.25 + Math.sin(i / 4) * 8;
    out.push({time: t, open: close - 1, high: close + 3, low: close - 3, close, volume: 1000 + i});
  }
  return out;
}

test('T-1106 1D auto-loads the previous session after the open so EMA 20 is ready', async ({page}: {page: Page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(NOW));
  const olderQueries: URLSearchParams[] = [];
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.origin === new URL(BASE_URL).origin && !u.pathname.startsWith('/mia-backend/') && !u.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    if (u.pathname.endsWith('/zerodha/candles/history')) {
      const query = u.searchParams;
      if (query.has('before')) {
        olderQueries.push(query);
        return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({source: 'SIMULATED', symbol: 'NIFTY', is_index: true,
          candles: bars('2026-10-16', '09:15:00', '15:25:00'), has_more: true})});
      }
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({source: 'SIMULATED', symbol: 'NIFTY', is_index: true,
        candles: bars('2026-10-19', '09:15:00', '09:35:00'), has_more: true})});
    }
    return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'unmocked fixture request'})});
  });
  await page.goto('/chart?symbol=NIFTY&kind=index');
  const frame = page.getByTestId('live-chart-frame');
  await expect(frame).toBeVisible();
  await expect.poll(() => olderQueries.length).toBe(1);
  expect(olderQueries[0].get('range')).toBe('MAX');
  expect(olderQueries[0].get('days')).toBe('7');
  await expect(frame).toHaveAttribute('data-session-divider', '2026-10-16');
  await expect(frame).not.toHaveAttribute('data-ema20-points', '0');
  await page.getByTestId('live-chart-indicators-menu').locator('summary').click();   // T-1142: indicators are a toolbar menu
  await expect(page.getByRole('button', {name: 'EMA 20', exact: true})).toBeVisible();
});
