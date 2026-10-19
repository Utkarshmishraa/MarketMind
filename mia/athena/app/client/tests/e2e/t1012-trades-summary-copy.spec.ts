import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const now = new Date('2026-10-19T10:05:00+05:30');
const at = now.toISOString();
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockTrades(page: Page) {
  const origin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    if (route.request().method() !== 'GET' && route.request().method() !== 'HEAD' && route.request().method() !== 'OPTIONS') return route.abort();
    const url = new URL(route.request().url());
    if (url.origin === origin && !url.pathname.startsWith('/mia-backend/') && !url.pathname.startsWith('/api/')) return route.continue();
    if (url.pathname.endsWith('/api/tracker/personal/positions')) return route.fulfill(json({as_of: at, source: 'SIMULATED',
      items: [{id: 'OPEN-1', status: 'OPEN', tradingsymbol: 'NIFTY26OCT25000CE', display_name: 'NIFTY OCT 25000 CE',
        underlying: 'NIFTY', kind: 'OPTION', side: 'BUY', quantity: 65, avg_price: 100, ltp: 102, pnl: 130,
        opened_at: at, levels: {status: 'UNAVAILABLE', reasons: ['fixture']}}],
      day: {date: '2026-10-19', trades: 1, open_legs: 1, entries_today: 1}, sync: {market: 'OPEN', last_sync_status: 'OK', last_ok_sync_at: at}}));
    if (url.pathname.endsWith('/api/tracker/personal/trades')) return route.fulfill(json({items: [], totals: null}));
    if (url.pathname.endsWith('/api/tracker/analytics')) return route.fulfill(json({overview: {}}));
    if (url.pathname.endsWith('/api/orchestrator/risk-day')) return route.fulfill(json({status: 'AVAILABLE', one_r: null, daily_budget: null, realised_net: null, open_risk: null, legs: []}));
    if (url.pathname.endsWith('/api/shell/context')) return route.fulfill(json({readOnly: true}));
    return route.fulfill(json({items: [], settings: [], mode: 'SIMULATED', status: 'UNKNOWN'}));
  });
}

test('T-1012 Trades shows one short reason for missing today totals and keeps open positions in view', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(now);
  await mockTrades(page);
  await page.goto('/personal-trades?pt=v1');

  const summary = page.getByTestId('day-summary');
  await expect(summary.getByTestId('today-summary-reason')).toHaveText('No trades closed today.');
  await expect(summary.getByTestId('today-summary-reason')).toHaveCount(1);
  await expect(summary.getByTestId('kpi-net')).toContainText('—');
  await expect(summary.getByTestId('kpi-gross')).toContainText('—');
  await expect(summary.getByTestId('kpi-charges')).toContainText('—');
  for (const id of ['kpi-net', 'kpi-gross', 'kpi-charges']) {
    await expect(summary.getByTestId(id)).not.toContainText(/UNAVAILABLE|no Tracker contract rows/i);
  }

  const open = page.getByRole('heading', {name: 'Open positions'});
  await expect(open).toBeVisible();
  await expect(page.getByText('NIFTY OCT 25000 CE', {exact: true})).toBeVisible();
  const box = await open.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.y + box!.height).toBeLessThan(768);
});
