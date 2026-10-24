import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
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
  await mockInsightContext(page, F.CONTEXT_CONFIG);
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

// T-1394 port (Options on the one-layout template, T-1402): the "Index move" question's "All indices" list (with its
// late 5-minute lines) moved to the Market & status panel (prices, no lines), and the question tabs became cards. Kept:
// switching the index back and forth while its OI arrives late leaves the last ladder drawn and saying what it loads,
// and no card or the ladder changes size (the FINNIFTY / MIDCAP pair has no OI: its 503 must not re-flow the page).
// Replaced: the index-row clicks are the "Context index" / "Index pair" switches of the tools card; the question-tab
// round trip is a drawer round trip of the "Change in open interest today" card (the cards stay put).
test('T-1145 Index move: index switches back and forth and a drawer round trip move nothing', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  const ladder = page.getByTestId('mi-ladder');
  await expect(ladder.locator('[data-strike]').first()).toBeVisible({timeout: 30_000});
  // the moved list: the index prices are rows of the Market panel, not a card of this page
  await expect(page.locator('[data-mi-card="indices"]')).toHaveCount(0);
  await expect(page.getByTestId('market-panel').locator('tr[data-index="FIN NIFTY"]')).toBeVisible();
  await installProbe(page, '[data-card], [data-testid="mi-ladder"]');
  const tools = page.getByTestId('mi-tools');
  const context = tools.getByRole('group', {name: 'Context index'});
  for (const name of ['BANKNIFTY', 'NIFTY', 'BANKNIFTY', 'NIFTY']) {   // there and back, letting its (late) OI land before the next click
    await context.getByRole('button', {name, exact: true}).click();
    // while the next index's OI loads (700 ms in this fixture), the last ladder stays drawn and says what it is loading
    await expect(ladder).toHaveAttribute('data-switching', /.+/);
    await expect(ladder.locator('[data-strike]').first()).toBeVisible();
    await expect(ladder).not.toHaveAttribute('data-switching', /.+/, {timeout: 5000});
  }
  const pair = tools.getByRole('group', {name: 'Index pair'});
  await pair.getByRole('button', {name: 'FINNIFTY & MIDCAP', exact: true}).click();   // no OI for this pair (503)
  await expect(page.getByTestId('market-insight-screen')).toHaveAttribute('data-symbol', 'FINNIFTY');
  await expect(ladder).not.toHaveAttribute('data-switching', /.+/, {timeout: 5000});
  await pair.getByRole('button', {name: 'NIFTY & BANKNIFTY', exact: true}).click();
  await expect(ladder.locator('[data-strike]').first()).toBeVisible({timeout: 5000});
  await expect(ladder).not.toHaveAttribute('data-switching', /.+/, {timeout: 5000});
  const clicks = await readProbe(page);
  console.log('T-1145 Index move probe (index switches):', JSON.stringify(clicks).slice(0, 600));
  expect(clicks.jumps, 'no card or the ladder changed size (T-1145 RECURRING)').toEqual({});
  expect(clicks.cls, 'layout shift while switching the index').toBeLessThan(0.05);
  // a drawer round trip: the cards come back at the same height
  const card = page.locator('[data-card="change"]');
  const before = (await card.boundingBox())!.height;
  await card.locator('.ui-card-title').click();
  await expect(page.locator('.ui-drawer[data-open="true"]')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
  expect(Math.round((await card.boundingBox())!.height), 'card height after a drawer round trip').toBe(Math.round(before));
});
