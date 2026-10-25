import fs from 'node:fs';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {mockBackends, AT} from './support/dashboard-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import * as F from '../market-insight-fixtures.js';
import {POSITIONS, TRADES} from './support/trades-fixtures';

// T-1515 (owner 23 Oct 2026 22:45: "response time of each page is too slow"). SIMULATED backends (the T-1405 fixture set),
// fixed wall clock. Each page shows its first fresh card with data (Charts: the chart) within the per-page budget, and reads
// each URL at most maxReadsPerUrl times on load, from ONE config: mia/config/ui/perf-budget.json (kpiReadyMsDevPc: the
// dev-PC / gate figure; the live machine's kpiReadyMs is checked by the post-deploy smoke). The Desk (/orchestrator) is
// the decisions service's own page and has its own load case (tests/e2e/desk-v2-cases.cjs T-966).
// The JS fetched up to the load event is recorded as an annotation against jsKB, not asserted (only a production build's
// bundles count). Live 23 Oct, with the chunks fetched in the first 30 s, the routes moved 254-319 KB against 230.
// @timing (gate aaab946c): a wall-clock budget, so scripts/client-e2e.sh runs it after the other specs on one worker
// (beside 8 workers and the gate's Python shards these pages took 1509-1892 ms; alone 290-520 ms on the same build).
const BUDGET = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../../config/ui/perf-budget.json'), 'utf8'));
const pageBudget = (name: string) => ({...BUDGET.defaults, ...Object.fromEntries(
  Object.entries(BUDGET.pages[name] || {}).filter(([, v]) => v !== null))});
const PAGES: [string, string][] = [['/dashboard', 'dashboard'], ['/personal-trades', 'trades'], ['/market-insight', 'options'],
  ['/chart', 'charts'], ['/news', 'news'], ['/backtesting', 'backtest'], ['/system', 'system']];

async function mockAll(page: Page) {
  await page.addInitScript(() => {
    // an idle SIMULATED stream: the app's EventSource readers open, nothing arrives
    class FixtureEventSource extends EventTarget {
      constructor(_url: string) { super(); queueMicrotask(() => this.dispatchEvent(new Event('open'))); }
      close() {}
    }
    Object.defineProperty(window, 'EventSource', {configurable: true, value: FixtureEventSource});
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
  // T-1561: Trades › Today draws its cards for the selected trade; with no Tracker reads answered it has no trade and so no
  // card, and "first content" could never be seen (the page itself was fine). The SIMULATED Tracker payloads of the Trades specs.
  await page.route('**/api/tracker/personal/positions*', route => route.fulfill({json: POSITIONS}));
  await page.route('**/api/tracker/personal/trades*', route => route.fulfill({json: TRADES}));
  await page.route('**/api/tracker/personal/prices*', route => route.fulfill({json: {items: [], quote: {state: 'LIVE', label: 'live (simulated)'}}}));
}

for (const [route, name] of PAGES) {
  test(`T-1515 ${route}: first content within the page budget, one read per URL on load @timing`, async ({page}, info) => {
    const budget = pageBudget(name);
    await page.clock.setFixedTime(new Date(AT));
    await mockAll(page);
    const reads = new Map<string, number>();
    let jsBytes = 0;
    page.on('request', req => {
      const u = new URL(req.url());
      if (req.method() === 'GET' && (u.pathname.startsWith('/api/') || u.pathname.startsWith('/mia-backend/'))) {
        u.searchParams.sort();
        reads.set(u.pathname + u.search, (reads.get(u.pathname + u.search) || 0) + 1);
      }
    });
    page.on('requestfinished', async req => {
      if (req.resourceType() === 'script') jsBytes += (await req.sizes().catch(() => ({responseBodySize: 0}))).responseBodySize;
    });
    const t0 = Date.now();
    await page.goto(route, {waitUntil: 'commit'});
    // first content: a fresh card showing data (more than its title, no "loading"), on Charts the explicit load control; the same
    // rule as the post-deploy smoke (scripts/page-timing.cjs hasDataShown)
    await page.waitForFunction(chart => {
      if (chart) return Boolean(document.querySelector('[data-testid="live-chart-load"]'));
      return [...document.querySelectorAll('[data-card][data-state="ok"]')].some(card => {
        const text = ((card as HTMLElement).innerText || '').trim();
        return text.length > 40 && !/loading|waiting for data/i.test(text);
      });
    }, route === '/chart', {timeout: 30_000, polling: 25});
    const firstContent = Date.now() - t0;
    await page.waitForLoadState('load');
    const timing = `${route}: first content ${firstContent} ms (budget ${budget.kpiReadyMsDevPc} ms); JS ${Math.round(jsBytes / 1024)} KB (jsKB ${budget.jsKB ?? 'not budgeted'})`;
    info.annotations.push({type: 'T-1515 timing', description: timing});
    console.log(`[T-1515] ${timing}`);
    expect(firstContent, `${route}: first content ${firstContent} ms`).toBeLessThanOrEqual(budget.kpiReadyMsDevPc);
    const repeated = [...reads].filter(([, n]) => n > budget.maxReadsPerUrl);
    expect(repeated, `${route}: a URL read more than ${budget.maxReadsPerUrl} time(s) on load`).toEqual([]);
  });
}
