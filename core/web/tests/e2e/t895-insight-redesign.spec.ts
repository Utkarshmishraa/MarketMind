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
    if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-895 fixture: endpoint not mocked'}, 503));
  });
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/ideas/list*', route => route.fulfill(json([])));
  await page.route('**/api/news*', route => route.fulfill(json({items: [], total: 0})));
  await page.route('**/api/market-data/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/ideas/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-data/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-data/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-data/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-data/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-data/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-data/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-data/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
}

// T-2621: the reads that change a card's urgency or contents after the grid is drawn: the contract catalogue (its 503
// marks Find a contract "act"), the ATM ±2 rows (Near-price signals "watch") and the past ideas. Each answer is held
// until the layout-shift observer runs, so "data arrives late" is reproduced on every run, never left to the machine's
// load (once, under a loaded combined run, the catalogue's late error moved every card: CLS 0.189).
const LATE_READS = ['**/api/ideas/contract-facts*', '**/api/market-data/signals/atm-signals*', '**/api/ideas/list*'];

async function holdReads(page: Page, patterns: string[]) {
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  for (const pattern of patterns) await page.route(pattern, async route => { await gate; return route.fallback(); });
  return release;
}

test('T-895 Market Insight does not shift layout during data polls or when a read answers late', async ({page}) => {
  const {w: width, h: height} = LAYOUT.viewports.laptop;
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  const release = await holdReads(page, LATE_READS);
  await page.goto('/market-insight?symbol=NIFTY');
  await expect(page.getByTestId('research-page')).toBeVisible({timeout: 30_000});
  await expect(page.locator('.ui-grid > [data-card="find"]')).toBeVisible({timeout: 30_000});
  await page.evaluate(() => {
    const w = window as unknown as {__cls: number; __moved: string[]};
    w.__cls = 0; w.__moved = [];
    new PerformanceObserver(list => {
      for (const entry of list.getEntries() as unknown as {value: number; hadRecentInput: boolean; sources?: {node?: Node | null}[]}[]) {
        if (entry.hadRecentInput) continue;
        w.__cls += entry.value;
        for (const source of entry.sources || []) {
          const el = source.node instanceof Element ? source.node : source.node?.parentElement;
          w.__moved.push(el?.closest('[data-card]')?.getAttribute('data-card') || el?.tagName || 'unknown');
        }
      }
    }).observe({type: 'layout-shift', buffered: false});
  });
  release();
  // every held read has landed: the catalogue's error, the near-price rows and the (empty) past ideas
  await expect(page.locator('[data-card="find"]')).toContainText('Could not read the contract catalogue');
  await expect(page.locator('[data-lead="signals"]')).toBeVisible();   // T-3218: the card's lead line
  await expect(page.getByTestId('research-ideas')).toHaveAttribute('data-state', 'empty');
  await page.waitForTimeout(11_000);   // the page's polls
  const {cls, moved} = await page.evaluate(() => {
    const w = window as unknown as {__cls: number; __moved: string[]};
    return {cls: w.__cls, moved: [...new Set(w.__moved)]};
  });
  expect(cls, `layout shifts moved: ${moved.join(', ')}`).toBe(0);
});
