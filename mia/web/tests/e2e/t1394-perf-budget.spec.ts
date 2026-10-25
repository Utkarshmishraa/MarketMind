import fs from 'node:fs';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {mockBackends, AT} from './support/dashboard-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import * as F from '../market-insight-fixtures.js';
import {POSITIONS, TRADES} from './support/trades-fixtures';

// T-1400: first content alone misses later layout shifts and slow interactions. Read every limit from the frozen config;
// the fixtures and clock are simulated, and the test never reads or changes a live service or the budget file.
const BUDGET = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../../config/ui/perf-budget.json'), 'utf8'));
const pages: [string, string][] = [['/dashboard', 'dashboard'], ['/personal-trades', 'trades'], ['/market-insight', 'options'],
  ['/chart', 'charts'], ['/news', 'news'], ['/backtesting', 'backtest'], ['/system', 'system']];
const pageBudget = (name: string) => ({...BUDGET.defaults, ...Object.fromEntries(
  Object.entries(BUDGET.pages[name] || {}).filter(([, value]) => value !== null))});

async function mockAll(page: Page) {
  await page.addInitScript(() => {
    class FixtureEventSource extends EventTarget {
      constructor(_url: string) { super(); queueMicrotask(() => this.dispatchEvent(new Event('open'))); }
      close() {}
    }
    Object.defineProperty(window, 'EventSource', {configurable: true, value: FixtureEventSource});
    (window as any).__reads = [];
    const fetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const request = input instanceof Request ? input : null;
      const method = String(init?.method || request?.method || 'GET').toUpperCase();
      if (method === 'GET') {
        const raw = typeof input === 'string' ? input : request?.url || String(input);
        const url = new URL(raw, location.href);
        if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/mia-backend/')) {
          url.searchParams.sort();
          (window as any).__reads.push({key: url.pathname + url.search, at: Date.now()});
        }
      }
      return fetch(input, init);
    };
    (window as any).__cls = 0;
    new PerformanceObserver(list => {
      for (const entry of list.getEntries() as any[]) if (!entry.hadRecentInput) (window as any).__cls += entry.value;
    }).observe({type: 'layout-shift', buffered: true});
  });
  await mockBackends(page);
  await page.route('**/api/operations/board', route => route.fulfill({json: BOARD_AI_ON}));
  const insight: Record<string, unknown> = {'context': F.CONTEXT_CONFIG, 'market/session': F.OPEN,
    'market/indices': F.INDICES, 'fyers/status': F.PROVIDER, 'oi/analytics/NIFTY': F.OI,
    'signals/atm-signals': F.ATM, 'signals/smart-money/NIFTY': F.SMART_MONEY,
    'signals/decision/NIFTY': F.DECISION, 'market/option-chain/NIFTY': F.CHAIN, 'confluence/NIFTY': F.CONFLUENCE};
  await page.route('**/api/market-insight/**', route => {
    const key = new URL(route.request().url()).pathname.split('/api/market-insight/')[1];
    return route.fulfill({json: insight[key] || {status: 'SIMULATED', items: [], dates: []}});
  });
  await page.route('**/api/orchestrator/paper-ledger*', route => route.fulfill({json: {items: [], day: {}, status: 'SIMULATED'}}));
  await page.route('**/api/orchestrator/backtest/families*', route => route.fulfill({json: {items: [], families: []}}));
  await page.route('**/api/orchestrator/test-day/runs*', route => route.fulfill({json: {runs: [], days: []}}));
  await page.route('**/api/news*', route => route.fulfill({json: {fetchedAt: AT, items: [], total: 0, page: {hasMore: false}}}));
  await page.route('**/api/tracker/personal/positions*', route => route.fulfill({json: POSITIONS}));
  await page.route('**/api/tracker/personal/trades*', route => route.fulfill({json: TRADES}));
  await page.route('**/api/tracker/personal/prices*', route => route.fulfill({json: {items: [], quote: {state: 'LIVE', label: 'live (simulated)'}}}));
}

for (const [route, name] of pages) {
  test(`T-1400 ${route}: configured load, JS, layout, interaction and read budgets @timing`, async ({page}, info) => {
    const budget = pageBudget(name);
    const transferSizes: Promise<{url: string; bytes: number}>[] = [];
    page.on('requestfinished', request => transferSizes.push(request.sizes()
      .then(sizes => ({url: request.url(), bytes: sizes.responseBodySize + sizes.responseHeadersSize}))
      .catch(() => ({url: request.url(), bytes: 0}))));
    await page.clock.install({time: new Date(AT)});
    await mockAll(page);
    await page.goto(route, {waitUntil: 'commit'});
    await page.waitForFunction(
      isChart => isChart
        ? Boolean(document.querySelector('[data-testid="live-chart-load"]'))
        : Boolean(document.querySelector('.ui-kpis[data-kpi-ready="true"]')),
      route === '/chart', {timeout: 30_000, polling: 25},
    );
    const firstContent = await page.evaluate(() => performance.now());
    await page.waitForLoadState('load');
    const jsKB = await page.evaluate(() => Math.ceil(performance.getEntriesByType('resource')
      .filter(entry => entry.name.includes('/_next/static/') && /\.js(?:\?|$)/.test(entry.name))
      .reduce((sum, entry) => sum + (entry as PerformanceResourceTiming).transferSize, 0) / 1024));

    // T-1515 owns the initial-load read count. The 10 s observation includes multiple scheduled polls (prices run every
    // second), so group request starts by the shortest live-read period and check one request per URL per poll.
    await page.evaluate(() => { (window as any).__reads = []; });
    await page.clock.runFor(BUDGET.app.firstWindowS * 1000);
    const cls = await page.evaluate(() => (window as any).__cls as number);
    const completedTransfers = await Promise.all(transferSizes);
    const transferKB = Math.ceil(completedTransfers.reduce((sum, row) => sum + row.bytes, 0) / 1024);
    const largestTransfers = [...completedTransfers].sort((a, b) => b.bytes - a.bytes).slice(0, 15)
      .map(row => `${Math.ceil(row.bytes / 1024)} KB ${new URL(row.url).pathname}`);
    const reads = await page.evaluate(() => (window as any).__reads as {key: string; at: number}[]);
    const perPoll = new Map<string, number>();
    for (const read of reads) {
      const poll = `${read.key} @ ${Math.floor(read.at / 1000)}`;
      perPoll.set(poll, (perPoll.get(poll) || 0) + 1);
    }
    const excessiveReads = [...perPoll].flatMap(([poll, count]) => {
      const url = poll.slice(0, poll.lastIndexOf(' @ '));
      return count > budget.maxReadsPerUrl ? [[url, count]] : [];
    });
    info.annotations.push({type: 'T-1400 measured', description: `${route}: content ${Math.round(firstContent)} ms; transfer ${transferKB} KB; JS ${jsKB} KB; CLS ${cls}; reads ${JSON.stringify(reads)}`});
    expect(firstContent, `${route}: first content`).toBeLessThanOrEqual(budget.kpiReadyMsDevPc);
    if (route === '/system' || route === '/personal-trades' || route === '/chart') {
      expect(transferKB, `${route}: first ${BUDGET.app.firstWindowS} s transfer; largest resources: ${largestTransfers.join(', ')}`)
        .toBeLessThanOrEqual(budget.transferKB);
    }
    if (budget.jsKB !== null) expect(jsKB, `${route}: JavaScript transfer`).toBeLessThanOrEqual(budget.jsKB);
    expect(cls, `${route}: cumulative layout shift across first poll window`).toBeLessThanOrEqual(budget.cls);
    expect(excessiveReads, `${route}: duplicate URL reads in the first poll window`).toEqual([]);

    const kpi = page.locator('.ui-kpis button').first();
    await expect(kpi).toBeVisible();
    await page.evaluate(() => {
      const button = document.querySelector('.ui-kpis button');
      if (!button) throw new Error('No KPI drawer control is available');
      (window as any).__drawerFrameMs = null;
      button.addEventListener('click', () => {
        const startedAt = performance.now();
        requestAnimationFrame(() => { (window as any).__drawerFrameMs = performance.now() - startedAt; });
      }, {once: true});
    });
    await kpi.click();
    await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => resolve())));
    await expect(page.locator('.ui-drawer[data-open="true"]')).toBeVisible();
    const drawerMs = await page.evaluate(() => (window as any).__drawerFrameMs as number);
    expect(drawerMs, `${route}: drawer first frame`).toBeLessThanOrEqual(budget.interactionMs.drawerFirstFrame);
  });
}
