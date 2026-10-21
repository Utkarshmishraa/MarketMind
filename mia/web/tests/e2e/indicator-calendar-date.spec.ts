import {test, expect} from './support/test';

test('date-only signal ages use India calendar days in the holdings analysis', async ({page}) => {
  await page.clock.setFixedTime(new Date('2026-10-15T01:00:00+05:30'));
  const manualRows = [
    {id: 'simulated', instrument: 'SIMEQA', qty: 3, avgCost: 100, ltp: 125, invested: 300, curVal: 375, pnl: 75},
  ];
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (!url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/zerodha/holdings/manual') && route.request().method() === 'GET') return route.fulfill({json: {
      rows: manualRows, count: manualRows.length, source: 'manual-store', updatedAt: null, migratedAt: null, rupees: true,
    }});
    if (url.pathname.endsWith('/holdings/SIMEQA/analysis')) return route.fulfill({json: {
      symbol: 'SIMEQA', summary: {lastClose: 125}, candles: [], strategies: [
        {id: 'today', name: 'SIMULATED today', signals: [{signal: 'BUY', date: '2026-10-15'}]},
        {id: 'older', name: 'SIMULATED older', signals: [{signal: 'SELL', date: '2026-10-13'}]},
      ],
    }});
    return route.fulfill({status: 503, json: {detail: 'SIMULATED: endpoint not used by this test'}});
  });
  await page.goto('/portfolio');
  await page.getByRole('button', {name: 'Analyze SIMEQA', exact: true}).click();
  await page.getByRole('button', {name: 'Position', exact: true}).click();
  const today = page.getByText('last signal today · no backtest win rate', {exact: true});
  await expect(today).toBeVisible();
  await expect(today).not.toHaveAttribute('title', /source clock ahead/);
  await expect(page.getByText('last signal 2d ago · no backtest win rate', {exact: true})).toBeVisible();
});
