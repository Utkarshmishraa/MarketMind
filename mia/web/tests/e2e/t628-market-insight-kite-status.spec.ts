import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

async function mockInsight(page: Page, marketOpen: boolean) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  const base = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-628 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/api/market-insight/context*', route => route.fulfill(json(F.CONTEXT_CONFIG)));
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(marketOpen ? F.OPEN : F.CLOSED)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json({
    ...F.INDICES, source: marketOpen ? 'KITE_LIVE' : 'KITE_CLOSED',
  })));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
}

test('Insight keeps its fixed-clock session label with the shared context loader', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page, true);
  // Only this local, read-only config endpoint uses the real Next.js adapter; every market endpoint stays mocked.
  await page.route('**/api/market-insight/context*', route => route.continue());
  const contextResponse = page.waitForResponse(response => new URL(response.url()).pathname === '/api/market-insight/context');
  await page.goto('/market-insight');
  const response = await contextResponse;
  expect(response.status()).toBe(200);
  const config = await response.json();
  expect(Object.keys(config).sort()).toEqual(Object.keys(F.CONTEXT_CONFIG).sort());
  expect(Object.keys(config.schedule).sort()).toEqual(Object.keys(F.CONTEXT_CONFIG.schedule).sort());
  expect(config.schedule).toEqual(F.CONTEXT_CONFIG.schedule);
  await expect(page.getByTestId('market-insight-source')).toHaveText('LIVE DATA');
});

for (const state of [
  {name: 'open', marketOpen: true, source: 'LIVE DATA'},
  {name: 'closed', marketOpen: false, source: 'RECORDED DATA'},
]) {
  // T-1141 / T-1399: Kite and the session are shown once, in the shell's Market & status panel; the page keeps only its data source
  test(`T-628 Market insight has one Kite status for ${state.name} data`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockInsight(page, state.marketOpen);
    await page.goto('/market-insight');
    const status = page.getByTestId('market-insight-source');
    await expect(status).toHaveText(state.source);
    await expect(page.getByTestId('market-panel').locator('[data-chip="kite"]')).toHaveCount(1);
    await expect(page.locator('[data-chip="kite"]'), 'Kite is shown once on the whole screen').toHaveCount(1);
    await expect(page.getByTestId('market-insight-screen')).not.toContainText(/KITE ACTIVE|SESSION UNKNOWN| IST/);
    await expect(page.getByText('KITE_CLOSED', {exact: true})).toHaveCount(0);
    if (!state.marketOpen) {
      await page.locator('[aria-label="Questions"] [data-q="q3"]').click();
      await page.locator('[data-drawer-launcher="chain"] button').click();
      const closed = page.locator('[data-drawer="chain"] [data-kind="CLOSED"]').first();
      await expect(closed).toBeVisible();
      // T-913: the chain payload's own stamp, never the old constant "last 15:30" (F&O closes 15:40 since 3 Aug 2026)
      await expect(closed.getByText('closed · as of 10:04', {exact: true})).toBeVisible();
      await expect(page.getByText(/last 15:30/)).toHaveCount(0);
      await expect(closed.locator('[data-tone="neutral"]')).toBeVisible();
      await expect(closed.locator('[data-tone="watch"], [data-tone="action"]')).toHaveCount(0);
    }
  });
}
