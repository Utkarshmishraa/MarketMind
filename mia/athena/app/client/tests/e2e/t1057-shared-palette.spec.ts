import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {VISUAL, expectScreen, linuxOnly} from './support/visual';

async function fixtures(page: Page) {
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    const json = (body: unknown) => route.fulfill({contentType: 'application/json', body: JSON.stringify(body)});
    if (url.pathname.endsWith('/broker/kite/status')) return json({connected: true});
    if (url.pathname.endsWith('/zerodha/holdings/manual')) return json({rows: [
      {id: 'simulated-1', instrument: 'RELIANCE', qty: 3, avgCost: 100, ltp: 125, invested: 300, curVal: 375, pnl: 75, netChg: 25, dayChg: 1.25},
      {id: 'simulated-2', instrument: 'INFY', qty: 1, avgCost: 200, ltp: 180, invested: 200, curVal: 180, pnl: -20, netChg: -10, dayChg: -.5},
    ], count: 2, rupees: true});
    if (url.pathname.endsWith('/zerodha/holdings')) return json([
      {symbol: 'RELIANCE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
      {symbol: 'INFY', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -.5},
    ]);
    if (url.pathname.includes('/analysis')) return json({
      summary: {lastClose: 125, currentRsi: 55}, candles: [], strategies: [],
      decisionPanelAnalysis: {signal: 'WATCH', price: {ltp: 125, pctChange: -1.5}, indicators: {rsi: 55}},
    });
    return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'SIMULATED T-1057 unavailable fixture'})});
  });
}

for (const [width, height] of [[1366, 768], [1673, 908]]) {
  test(`T-1057 portfolio and stock decision palette ${width}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await fixtures(page);
    await page.goto('/portfolio');
    const analyze = page.getByRole('button', {name: 'Analyze RELIANCE', exact: true});
    await expect(analyze).toBeVisible();
    await expectScreen(page, `portfolio-${width}x${height}`);
    await analyze.click();
    await expect(page.getByText('UNIFIED DECISION ANALYSIS', {exact: true})).toBeVisible();
    const change = page.getByText('-1.5%', {exact: true});
    await expect(change).toBeVisible();
    expect(await change.evaluate(el => (el as HTMLElement).style.color)).toBe('var(--sell-text)');
    await expectScreen(page, `stock-analysis-${width}x${height}`);
  });
  test(`T-1057 legacy settings palette ${width}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await fixtures(page);
    await page.goto('/settings?settings=v1');
    await expect(page.getByText('Try the new Settings layout', {exact: true})).toBeVisible();
    await expectScreen(page, `legacy-settings-${width}x${height}`);
  });
}
