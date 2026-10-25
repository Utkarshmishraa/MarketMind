import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

async function fixtures(page: Page, strategies: object[] = []) {
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  // No live-price stream in this fixture: the stream's own answer raced the 503 REST read, so the price chip showed
  // either "UNAVAILABLE" bare or with the read's reason depending on timing. Only the REST read decides here.
  await page.addInitScript(() => {
    class OfflineStream extends EventTarget { close() {} }
    Object.defineProperty(window, 'EventSource', {value: OfflineStream, configurable: true});
  });
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    const json = (body: unknown) => route.fulfill({contentType: 'application/json', body: JSON.stringify(body)});
    if (url.pathname.endsWith('/broker/kite/status')) return json({connected: true});
    if (url.pathname.endsWith('/zerodha/live-prices')) return route.fulfill({status: 503, contentType: 'application/json',
      body: JSON.stringify({detail: 'Kite WebSocket is disconnected — holding prices may be stale until it reconnects.'})});
    if (url.pathname.endsWith('/zerodha/holdings/manual')) return json({rows: [
      {id: 'simulated-1', instrument: 'RELIANCE', qty: 3, avgCost: 100, ltp: 125, invested: 300, curVal: 375, pnl: 75, netChg: 25, dayChg: 1.25},
      {id: 'simulated-2', instrument: 'INFY', qty: 1, avgCost: 200, ltp: 180, invested: 200, curVal: 180, pnl: -20, netChg: -10, dayChg: -.5},
    ], count: 2, rupees: true});
    if (url.pathname.endsWith('/zerodha/holdings')) return json([
      {symbol: 'RELIANCE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
      {symbol: 'INFY', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -.5},
    ]);
    if (url.pathname.includes('/analysis')) return json({
      summary: {lastClose: 125, currentRsi: 55, rsiLabel: 'neutral', high52w: 140, low52w: 90, drawdownFromHighPct: -10.71,
        supertrend: 'bullish', atr: 2, avgVolume20d: 100000, ema50: 120, ema200: 110}, candles: [], strategies,
      decisionPanelAnalysis: {signal: 'WATCH', price: {ltp: 125, pctChange: -1.5}, indicators: {rsi: 55}},
    });
    return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'SIMULATED T-1057 unavailable fixture'})});
  });
}

for (const [width, height] of [[1366, 768], [1673, 908]]) {
  test(`T-1057 portfolio and stock decision palette ${width}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await fixtures(page);
    await page.goto('/portfolio');
    const kiteRows = page.getByTestId('kite-holdings-table').locator('tbody tr');
    await expect(kiteRows).toHaveCount(2);
    const secondKiteRowFits = await kiteRows.nth(1).evaluate(row => {
      const panel = row.closest('[data-testid="kite-holding-tiles"]');
      return {fits: row.getBoundingClientRect().bottom <= panel.getBoundingClientRect().bottom,
        rowBottom: row.getBoundingClientRect().bottom, panelBottom: panel.getBoundingClientRect().bottom,
        panelHeight: panel.clientHeight, scrollHeight: panel.scrollHeight};
    });
    expect(secondKiteRowFits, JSON.stringify(secondKiteRowFits)).toMatchObject({fits: true});
    const analyze = page.getByRole('button', {name: 'Analyze RELIANCE', exact: true});
    await expect(analyze).toBeVisible();
    await expect(page.getByText('Kite WebSocket is disconnected — holding prices may be stale until it reconnects.', {exact: true}).first()).toBeVisible();
    // the first live-price read has finished (its 503 is the fixture), so the capture is not mid-refresh
    await expect(page.getByRole('button', {name: /Refresh Live Prices/})).toBeVisible();
    await expect(page.locator('[data-state="UNAVAILABLE"][aria-label*="Kite WebSocket is disconnected"]')).toBeVisible();
    await analyze.click();
    await expect(page.getByText('UNIFIED DECISION ANALYSIS', {exact: true})).toBeVisible();
    const change = page.getByText('-1.5%', {exact: true});
    await expect(change).toBeVisible();
    expect(await change.evaluate(el => (el as HTMLElement).style.color)).toBe('var(--sell-text)');
  });
  // T-1198: the legacy Settings fixture capture is gone with the component; its Accounts part is System › Accounts.
}

test('T-1057 stock analysis close button has a descriptive accessible name', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await fixtures(page);
  await page.goto('/portfolio');
  await page.getByRole('button', {name: 'Analyze RELIANCE', exact: true}).first().click();
  await expect(page.getByText('UNIFIED DECISION ANALYSIS', {exact: true})).toBeVisible();
  const close = page.getByRole('button', {name: 'Close stock analysis', exact: true});
  await expect(close).toBeVisible();
  await close.click();
  await expect(page.getByText('UNIFIED DECISION ANALYSIS', {exact: true})).toHaveCount(0);
});

test('T-1849 large strategy prices use Indian digit grouping', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await fixtures(page, [{id: 'ema_cross', name: 'EMA Cross', signals: [
    {date: '2026-10-08', signal: 'BUY', price: 123456.78, note: 'SIMULATED'},
  ], backtest: {openTrade: {entryDate: '2026-10-08', entry: 234567.89}}}]);
  await page.goto('/portfolio');
  await page.getByRole('button', {name: 'Analyze RELIANCE', exact: true}).first().click();
  await expect(page.getByText('UNIFIED DECISION ANALYSIS', {exact: true})).toBeVisible();
  await page.getByRole('button', {name: 'Strategies', exact: true}).click();
  const signals = page.locator('.signals-table tbody');
  await expect(signals.locator('tr').first().locator('td').nth(2)).toHaveText('₹1,23,456.78');
  await expect(page.getByText('Open trade entered 2026-10-08 at ₹2,34,567.89')).toBeVisible();
});

test('T-1057 stock analysis keeps a visible focus ring on its symbol retry field', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await fixtures(page);
  await page.route('**/RELIANCE/analysis*', route => route.fulfill({status: 200, contentType: 'application/json',
    body: JSON.stringify({error: 'No candle data available'})}));
  await page.goto('/portfolio');
  await page.getByRole('button', {name: 'Analyze RELIANCE', exact: true}).first().click();
  const retry = page.getByPlaceholder('NSE symbol, e.g. COCHINSHIP');
  await expect(retry).toBeVisible();
  await retry.focus();
  expect(await retry.evaluate(input => getComputedStyle(input).outlineStyle)).not.toBe('none');
});

test('T-1057 stock analysis gives the symbol retry field an accessible name', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await fixtures(page);
  let analysisMocked = false;
  await page.route('**/RELIANCE/analysis*', route => {
    analysisMocked = true;
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({error: 'No candle data available'})});
  });
  await page.goto('/portfolio');
  await page.getByRole('button', {name: 'Analyze RELIANCE', exact: true}).first().click();
  await expect(page.getByText('No candle data available', {exact: true})).toBeVisible();
  expect(analysisMocked).toBe(true);
  await expect(page.getByRole('textbox', {name: 'NSE symbol to retry candle lookup'})).toBeVisible();
});
