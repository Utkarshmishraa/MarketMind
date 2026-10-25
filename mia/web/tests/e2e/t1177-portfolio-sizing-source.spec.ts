import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

// T-1177 (owner 21 Oct, "one engine one role"): the Orchestrator (Desk) is the only risk and sizing authority. On
// Portfolio, Analyze -> the stock decision panel shows "Sizing comes from the Desk" with its source, and no longer offers
// The server's own capital / max-loss sizing form (that engine is retired). SIMULATED payloads only: every backend
// request is answered here and anything unmocked is refused; the clock is fixed to a trading-day session time.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t1177-portfolio-sizing-source   (the gate: bash scripts/client-e2e.sh)
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const AT = '2026-10-08T11:41:58+05:30';   // Thursday 8 Oct 2026, mid-session
const DECISION = {
  signal: 'BREAKOUT', price: {ltp: 125, current: 125, pctChange: 1.25}, indicators: {rsi: 55},
  decisionEnvelope: {
    scope: 'technical_trigger_only', summary: 'SIMULATED fixture envelope',
    plan: {status: 'actionable', atrStop: 121, technicalStop: 122, referenceEntry: 125, effectiveStop: 122, targets: []},
    positionSizing: {status: 'desk', source: 'Orchestrator (Desk)', reason: 'Sizing comes from the Desk.'},
  },
};

async function fixtures(page: Page, analysisUrls: string[], decision = DECISION) {
  await page.clock.setFixedTime(new Date(AT));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    const json = (body: unknown) => route.fulfill({contentType: 'application/json', body: JSON.stringify(body)});
    if (url.pathname.endsWith('/broker/kite/status')) return json({connected: true});
    if (url.pathname.endsWith('/zerodha/live-prices')) return json({prices: {}});
    if (url.pathname.endsWith('/zerodha/holdings/manual')) return json({rows: [
      {id: 'simulated-1', instrument: 'RELIANCE', qty: 3, avgCost: 100, ltp: 125, invested: 300, curVal: 375, pnl: 75, netChg: 25, dayChg: 1.25},
    ], count: 1, rupees: true});
    if (url.pathname.endsWith('/zerodha/holdings')) return json([{symbol: 'RELIANCE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25}]);
    if (url.pathname.includes('/analysis')) {
      analysisUrls.push(url.pathname + url.search);
      if (url.pathname.includes('/tickers/')) return json(DECISION);
      return json({summary: {lastClose: 125, currentRsi: 55, rsiLabel: 'neutral', high52w: 140, low52w: 90, drawdownFromHighPct: -10.71,
        supertrend: 'bullish', atr: 2, avgVolume20d: 100000, ema50: 120, ema200: 110}, candles: [], strategies: [],
      decisionPanelAnalysis: decision});
    }
    return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'SIMULATED T-1177 unavailable fixture'})});
  });
}

test('cached stock analysis age advances with the fixed clock without refreshing', async ({page}) => {
  const analysisUrls: string[] = [];
  await page.clock.install({time: new Date(AT)});
  await page.setViewportSize({width: 1366, height: 768});
  await fixtures(page, analysisUrls, {...DECISION, _fromCache: true, _snapshotAge: 14});
  await page.goto('/portfolio');
  await page.getByRole('button', {name: 'Analyze RELIANCE', exact: true}).first().click();
  await expect(page.getByText('⚡ Snapshot · 14s ago · same data as alert card', {exact: true})).toBeVisible();
  const readsBeforeClockAdvance = [...analysisUrls];

  await page.clock.fastForward(1000);

  await expect(page.getByText('⚡ Snapshot · 15s ago · same data as alert card', {exact: true})).toBeVisible();
  expect(analysisUrls).toEqual(readsBeforeClockAdvance);
});

for (const [width, height] of [[1366, 768], [1673, 908]]) {
  test(`T-1177 Portfolio stock panel names the Desk as the sizing source ${width}`, async ({page}) => {
    const analysisUrls: string[] = [];
    await page.setViewportSize({width, height});
    await fixtures(page, analysisUrls);
    await page.goto('/portfolio');
    const analyze = page.getByRole('button', {name: 'Analyze RELIANCE', exact: true}).first();
    await expect(analyze).toBeVisible();
    await analyze.click();
    await expect(page.getByText('UNIFIED DECISION ANALYSIS', {exact: true})).toBeVisible();
    await expect(page.getByText('How this trigger score is built (not yet checked against past data)', {exact: true})).toBeVisible();

    // FUNCTIONAL: the Orchestrator is named as the sizing source; the retired local form and figures are gone.
    const source = page.getByTestId('stock-sizing-source');
    await expect(source).toHaveText('Sizing comes from the Desk');
    await expect(page.getByText('Source: Orchestrator (Desk). Personal limits are advisory. It is not an order.', {exact: true})).toBeVisible();
    await expect(page.getByText('RISK-BASED POSITION SIZE', {exact: true})).toHaveCount(0);
    await expect(page.getByRole('spinbutton')).toHaveCount(0);
    await expect(page.getByRole('button', {name: 'Calculate', exact: true})).toHaveCount(0);
    await expect(page.getByText('Whole shares', {exact: true})).toHaveCount(0);

    // UX: the source line sits inside the visible panel (a trader reads it without hunting).
    await source.scrollIntoViewIfNeeded();
    await expect(source).toBeInViewport();

    // Refresh re-reads the analysis without any capital / loss inputs.
    await page.getByRole('button', {name: '↺ Refresh scan', exact: true}).click();
    await expect.poll(() => analysisUrls.some(u => u.includes('/tickers/') && u.includes('force=true'))).toBe(true);
    expect(analysisUrls.filter(u => /account_value|risk_percent/.test(u))).toEqual([]);
  });
}
