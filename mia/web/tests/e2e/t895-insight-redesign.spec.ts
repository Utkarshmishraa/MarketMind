import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {mockInsightContext} from './support/config-context';
import {mockShell} from './support/shell-fixtures';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

async function mockInsight(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-895 fixture: endpoint not mocked'}, 503));
  });
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/mia-backend/orchestrator/api/orchestrator/ideas*', route => route.fulfill(json([])));
  await page.route('**/api/news*', route => route.fulfill(json({items: [], total: 0})));
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
}

test('T-895 Market Insight does not shift layout during data polls', async ({page}) => {
  const {w: width, h: height} = LAYOUT.viewports.laptop;
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  await page.goto('/market-insight?symbol=NIFTY');
  await expect(page.getByTestId('research-page')).toBeVisible({timeout: 30_000});
  await page.evaluate(() => {
    (window as unknown as {__cls: number}).__cls = 0;
    new PerformanceObserver(list => {
      for (const entry of list.getEntries() as unknown as {value: number; hadRecentInput: boolean}[]) {
        if (!entry.hadRecentInput) (window as unknown as {__cls: number}).__cls += entry.value;
      }
    }).observe({type: 'layout-shift', buffered: false});
  });
  await page.waitForTimeout(11_000);
  expect(await page.evaluate(() => (window as unknown as {__cls: number}).__cls)).toBe(0);
});
