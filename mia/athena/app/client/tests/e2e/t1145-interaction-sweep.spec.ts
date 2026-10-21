import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {installProbe, readProbe} from './support/stability';
import * as F from '../market-insight-fixtures.js';

// T-1145 strict interaction sweep (owner 20 Oct): click each control back and forth and require no layout shift and no
// card that changes height. SIMULATED data, fixed clock. Index move: the 5-minute index lines arrive LATE (delayed mock)
// as they do live; before the fix their 0 px placeholders made 'All indices' grow 204 -> 316 px when they landed,
// which read as the page reloading.

async function mockInsight(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    if (url.pathname.endsWith('/zerodha/candles/history')) {   // the index lines: late, like a live Kite read
      await new Promise(r => setTimeout(r, 1200));
      const closes = Array.from({length: 40}, (_, i) => 25000 + Math.round(Math.sin(i / 5) * 40));
      return route.fulfill(json({candles: closes.map((c, i) => ({time: i, open: c, high: c, low: c, close: c}))}));
    }
    return route.fulfill(json({detail: 'T-1145 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/api/market-insight/context*', r => r.fulfill(json(F.CONTEXT_CONFIG)));
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', r => r.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', r => r.fulfill(json(F.PROVIDER)));
  // T-1145 RECURRING (owner 20 Oct): live, a newly picked index's OI arrives late, and FINNIFTY / MIDCPNIFTY carry no
  // strikes in the NIFTY & BANKNIFTY pair; that emptied the ladder and re-flowed the page
  await page.route('**/api/market-insight/oi/analytics/**', async r => {
    const symbol = new URL(r.request().url()).pathname.split('/').pop() || '';
    await new Promise(res => setTimeout(res, 700));
    if (/FIN|MIDCP|MIDCAP/i.test(symbol)) return r.fulfill(json({detail: 'SIMULATED: no OI for this index'}, 503));
    return r.fulfill(json(F.OI));
  });
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/**', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/**', r => r.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/**', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/**', r => r.fulfill(json(F.CONFLUENCE)));
}

test('T-1145 Index move: late index lines, index clicks back and forth and a tab round trip move nothing', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  await page.getByRole('tab', {name: /Index move/}).click();
  await expect(page.locator('[data-mi-card="indices"]')).toBeVisible();
  await installProbe(page, '[data-mi-card], [data-testid="mi-ladder"], [data-testid="mi-panel"]');   // before the late lines land
  await expect(page.locator('[data-mi-card="indices"] svg[data-testid="idx-spark"]').first()).toBeVisible({timeout: 10_000});
  const rows = page.locator('[data-mi-card="indices"] li');
  const ladder = page.getByTestId('mi-ladder');
  for (const i of [1, 0, 2, 0, 3, 0]) {   // there and back, each index, letting its (late) OI land before the next click
    await rows.nth(i).click();
    // while the next index's OI loads (700 ms in this fixture), the last ladder stays drawn and says what it is loading
    await expect(ladder).toHaveAttribute('data-switching', /.+/);
    await expect(ladder.locator('[data-strike]').first()).toBeVisible();
    await expect(ladder).not.toHaveAttribute('data-switching', /.+/, {timeout: 5000});
  }
  const clicks = await readProbe(page);
  console.log('T-1145 Index move probe (index clicks):', JSON.stringify(clicks).slice(0, 600));
  expect(clicks.jumps, 'no card, the ladder or the question panel changed size (T-1145 RECURRING)').toEqual({});
  expect(clicks.cls, 'layout shift while clicking the indices').toBeLessThan(0.05);
  // a tab round trip: the index lines are drawn at once (cached), so the All indices card comes back at the same height
  const card = page.locator('[data-mi-card="indices"]');
  const before = (await card.boundingBox())!.height;
  await page.getByRole('tab', {name: /OI concentration/}).click();
  await page.getByRole('tab', {name: /Index move/}).click();
  await expect(card.locator('svg[data-testid="idx-spark"]').first()).toBeVisible();
  expect(Math.round((await card.boundingBox())!.height), 'All indices card height after a tab round trip').toBe(Math.round(before));
});
