import {test, expect, type Page} from './support/test';
import {mockBackends, AT} from './support/dashboard-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import * as F from '../market-insight-fixtures.js';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH, mockInsightContext} from './support/config-context';

const SHELL_REASON = 'T-1399 B4 moves the shell polls';
const SHELL_PATHS = new Set([`/mia-backend/orchestrator${CONFIG_CONTEXT_PATH}`, SHELL_MACHINE_PATH, '/api/shell/stream', '/api/shell/health',
  '/mia-backend/orchestrator/api/orchestrator/session/mode', '/api/broker/kite/status',
  '/mia-backend/server/broker/kite/status', '/mia-backend/server/session/today',
  '/mia-backend/orchestrator/api/market/indices', '/mia-backend/orchestrator/api/operations/board',
  '/mia-backend/orchestrator/api/orchestrator/settings-overview',
  '/mia-backend/orchestrator/api/orchestrator/desk/day-policy',
  '/mia-backend/orchestrator/api/orchestrator/alerts/acks']);
const shellOwned = (url: string) => {
  const u = new URL(url, 'http://fixture');
  return SHELL_PATHS.has(u.pathname) || (u.pathname.endsWith('/api/orchestrator/monitor') && u.searchParams.get('view') === 'alerts');
};

// Same condition as client.isFetching() === 0, but a failure names the queries still fetching (T-1394: under the paused
// clock a read that waits on a timer, e.g. a retry back-off or an abort timeout, never settles; the key says which).
async function settled(page: Page) {
  await expect.poll(() => page.evaluate(() => {
    const client = (window as any).__TANSTACK_QUERY_CLIENT__;
    if (!client) return -1;
    const busy = client.getQueryCache().getAll().filter((q: any) => q.state.fetchStatus === 'fetching').map((q: any) => JSON.stringify(q.queryKey));
    return busy.length ? `still fetching: ${busy.join(' ')}` : 0;
  }), {message: 'every query settles'}).toBe(0);
}

// /trades is /personal-trades in this checkout; /insight redirects to /market-insight.
for (const [label, path] of [['/', '/'], ['/dashboard', '/dashboard'], ['/trades', '/personal-trades'],
  ['/insight', '/insight'], ['/chart', '/chart'], ['/backtesting', '/backtesting'],
  ['/system', '/system'], ['/system?view=services', '/system?view=services'], ['/development', '/development'], ['/orchestrator', '/orchestrator']]) {
  test(`T-1405 ${label}: one read per URL on each poll, zero hidden reads`, async ({page}, info) => {
    await page.clock.install({time: new Date(AT)});
    await page.clock.pauseAt(new Date(Date.parse(AT) + 1000));
    await page.addInitScript(() => {
      // A persistent, idle SIMULATED stream: an HTTP-503 SSE mock would test browser reconnects as data polls.
      class FixtureEventSource extends EventTarget {
        constructor(_url: string) { super(); queueMicrotask(() => this.dispatchEvent(new Event('open'))); }
        close() {}
      }
      Object.defineProperty(window, 'EventSource', {configurable: true, value: FixtureEventSource});
    });
    await mockBackends(page);
    await page.route('**/api/operations/board', route => route.fulfill({json: BOARD_AI_ON}));
    // T-1208: the Insight context is the config/context read (shared with the shell: one request)
    await mockInsightContext(page, F.CONTEXT_CONFIG);
    const insight: Record<string, unknown> = {'market/session': F.OPEN,
      'market/indices': F.INDICES, 'fyers/status': F.PROVIDER, 'oi/analytics/NIFTY': F.OI,
      'signals/atm-signals': F.ATM, 'signals/smart-money/NIFTY': F.SMART_MONEY,
      'signals/decision/NIFTY': F.DECISION, 'market/option-chain/NIFTY': F.CHAIN, 'confluence/NIFTY': F.CONFLUENCE};
    await page.route('**/api/market-insight/**', route => {
      const key = new URL(route.request().url()).pathname.split('/api/market-insight/')[1];
      return route.fulfill({json: insight[key] || {status: 'SIMULATED', items: [], dates: []}});
    });
    await page.route('**/development/board', route => route.fulfill({json: {items: [], task_count: 0, done_count: 0, source: 'SIMULATED'}}));
    await page.route('**/development/summary', route => route.fulfill({json: {items: [], task_count: 0, done_count: 0, source: 'SIMULATED'}}));
    await page.route('**/api/orchestrator/paper-ledger*', route => route.fulfill({json: {items: [], day: {}, status: 'SIMULATED'}}));
    await page.route('**/api/orchestrator/backtest/families*', route => route.fulfill({json: {items: [], families: []}}));
    await page.route('**/api/orchestrator/test-day/runs*', route => route.fulfill({json: {runs: [], days: []}}));
    // T-1394: the Dashboard reads the news feed now (KPI "News on your stocks", the Market news card); the fixture serves
    // it like every other read of the page (a 503 left the app's single default retry pending under the paused clock)
    await page.route('**/api/news*', route => route.fulfill({json: {fetchedAt: AT, items: [], total: 0, page: {hasMore: false}}}));
    let reads: string[] = [];
    page.on('request', req => {
      const u = new URL(req.url());
      if (req.method() === 'GET' && (u.pathname.startsWith('/api/') || u.pathname.startsWith('/mia-backend/'))) {
        u.searchParams.sort();
        reads.push(u.pathname + u.search);
      }
    });
    await page.goto(path);
    if (path === '/chart') {
      // Let React's Suspense commit timer run after the dynamic chart chunk resolves.
      await expect(page.getByLabel('Loading chart', {exact: true}).or(page.getByTestId('chart'))).toBeVisible();
      await page.clock.runFor(1000);
    }
    await expect(page.locator('main, [data-testid="chart"]').first()).toBeVisible();
    if (path === '/' || path === '/dashboard') {
      await expect(page.getByTestId('heatmap').getByRole('button', {name: /^HDFCBANK/})).toBeVisible();
    }
    if (path === '/system?view=services') {   // T-2445: the per-service page (was System › Health)
      // T-1394 port (T-1403): the research scans open from the Nightly jobs card into the drawer; the card grid is placed
      // once the board and the Kite status answered, so the paused clock is stepped until the card is there
      const jobs = page.locator('[data-card="jobs"]');
      await expect.poll(async () => { if (!await jobs.count()) await page.clock.runFor(250); return jobs.count(); }, {timeout: 20_000}).toBe(1);
      await jobs.getByRole('button', {name: 'Research scans', exact: true}).click();
    }
    await settled(page);
    await page.clock.fastForward(2000);   // settle fixture failures with the app's existing single retry
    await settled(page);
    await page.clock.runFor(1);
    await settled(page);
    const initial = reads;
    expect(initial.length, 'the guard observed actual backend reads').toBeGreaterThan(0);
    const results: object[] = [];
    for (let poll = 1; poll <= 2; poll++) {
      reads = [];
      // fastForward fires each due interval once, without sleeping through the slowest 60 s cadence.
      await page.clock.fastForward(60_000);
      await settled(page);
      const counts = reads.reduce<Record<string, number>>((acc, url) => ({...acc, [url]: (acc[url] || 0) + 1}), {});
      results.push({poll, counts});
      for (const [url, count] of Object.entries(counts)) {
        if (shellOwned(url)) info.annotations.push({type: SHELL_REASON, description: `${poll}: ${url} = ${count}`});
        else expect(count, `${label} poll ${poll}: ${url}`).toBe(1);
      }
      expect(reads.length, 'polling remains active while visible').toBeGreaterThan(0);
    }
    reads = [];
    await page.evaluate(() => {
      Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
      Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'hidden'});
      document.dispatchEvent(new Event('visibilitychange'));
      window.dispatchEvent(new Event('visibilitychange'));
    });
    await page.clock.fastForward(600_000);
    await settled(page);
    const hidden = reads.filter(url => !shellOwned(url));
    expect(hidden, `${label}: hidden page requests`).toEqual([]);
    results.push({hidden: reads, shellReason: SHELL_REASON});
    await info.attach('poll-request-counts', {body: JSON.stringify({initial, results}, null, 2), contentType: 'application/json'});
  });
}
