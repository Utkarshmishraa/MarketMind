import { expect, test } from './support/test';

// T-627 repairs stale page contracts: dashboard v1 headings were retired in favour of the canonical t552 v2 suite;
// news stories are article headings, and backtests require the symbol/date inputs before a run can be submitted.
async function mockServerApi(page) {
  await page.clock.setFixedTime(new Date('2026-10-01T12:00:00+05:30'));
  await page.route('**/mia-backend/server/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const backendPath = url.pathname.replace(/^\/mia-backend\/server/, '');
    const pathname = backendPath.startsWith('/wealth/backtest/')
      ? backendPath.replace('/wealth/backtest/', '/api/backtest/')
      : `/api${backendPath}`;
    const { searchParams } = url;
    const method = request.method();

    if (pathname === '/api/tickers/universe' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          items: [
            {
              symbol: 'RELIANCE',
              companyName: 'Reliance Industries',
              lastSignal: 'BUY',
              currentPrice: 1450,
              dayChangePct: 1.2,
              adtvCr: 325,
            },
            {
              symbol: 'TCS',
              companyName: 'Tata Consultancy Services',
              lastSignal: 'SELL',
              currentPrice: 3200,
              dayChangePct: -0.8,
              adtvCr: 220,
            },
            {
              symbol: 'INFY',
              companyName: 'Infosys',
              lastSignal: 'BUY',
              currentPrice: 1650,
              dayChangePct: 0.3,
              adtvCr: 5,
            },
          ],
          total: 3,
          offline: false,
        }),
      });
      return;
    }

    if (pathname === '/api/orchestrator/ideas/top' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          mode: 'LIVE',
          as_of: '2026-10-01',
          buy: [{
            rank: 1, symbol: 'OMNI', side: 'BUY', family: 'BREAKOUT', status: 'APPROACHING', score: 87.6,
            trigger: 614, close: 608.65, distance_pct: 0.88, reasons: ['20-session high breakout'],
            levels_if_triggered: { entry: 614, target: 636.95, stop: 568.1 }, contract_to_watch: null,
            instrument_note: 'Cash equity — no listed options; equity idea only',
          }],
          sell: [{
            symbol: 'APLAPOLLO', side: 'SELL', family: 'INTRADAY_BREAKDOWN', status: 'TRIGGERED', score: null,
            entry: 51, stop: 42, targets: [60, 65, 72], reasons: ['broke below opening-range low'],
            contract_to_watch: { label: 'APLAPOLLO 27 OCT 2140 PE', lot_size: 350, option_type: 'PE' },
          }],
          scan: { universe: { name: 'NIFTY TOTAL MARKET', with_current_bars: 740 }, config_version: 'test' },
          state: { state: 'IDLE' },
          test_mode: { enabled: false },
          disclaimer: 'Decision support only.',
        }),
      });
      return;
    }

    if (pathname === '/api/tickers/scan/status' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ running: false, lastRunAt: '2026-06-20T10:00:00Z' }),
      });
      return;
    }

    if (pathname === '/api/news' && method === 'GET') {
      const offset = Number(searchParams.get('offset') || 0);
      const items = offset === 0
        ? [{
            id: 'news-1',
            title: 'Markets open higher on broad buying',
            description: 'Large-cap shares advanced across several sectors.',
            source: 'Market Desk',
            region: 'IN',
            publishedAt: '2026-06-20T10:00:00Z',
            url: 'https://example.com/news-1',
            tickers: ['NIFTY'],
          }]
        : [{
            id: 'news-2',
            title: 'Banking stocks lead the afternoon session',
            description: 'Financial shares remained firm through the session.',
            source: 'Market Desk',
            region: 'IN',
            publishedAt: '2026-06-20T11:00:00Z',
            url: 'https://example.com/news-2',
          }];
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          items,
          total: 2,
          page: { hasMore: offset === 0 },
          fetchedAt: '2026-06-20T11:00:00Z',
        }),
      });
      return;
    }

    if (pathname === '/api/backtest/runs' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          items: [
            { id: 'run-1', symbol: searchParams.get('symbol') || 'RELIANCE', strategy: 'default', winRate: 64, trades: 18, profitFactor: 1.34, summary: 'Recent run' },
          ],
        }),
      });
      return;
    }

    if (pathname === '/api/backtest/run' && method === 'POST') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true, runId: 'run-2', winRate: 71, trades: 22, profitFactor: 1.58 }),
      });
      return;
    }

    if (pathname === '/api/knowledge/search' && method === 'GET') {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          items: [
            {
              id: 'kb-1',
              title: 'Reliance catalyst snapshot',
              symbol: searchParams.get('symbol') || 'RELIANCE',
              sourceType: searchParams.get('source_type') || 'news',
              snippet: 'Refining margin pressure is easing while the consumer mix remains stable.',
            },
          ],
        }),
      });
      return;
    }

    if (pathname === '/api/metrics' || pathname.includes('/api/ai/')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true }),
      });
      return;
    }

    await route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: JSON.stringify({ detail: `T-627 fixture: unexpected server request ${pathname}` }),
    });
  });
}

// The previous dashboard assertion duplicated v1 headings and is retired: t552 is the canonical mocked Dashboard suite.

test('news feed is unfiltered and supports pagination', async ({ page }) => {
  await mockServerApi(page);
  await page.goto('/ai/news');
  // T-1403 P7: News › India (the old /ai/news lands here); stories are cards, the filters sit in the Find stories card
  await expect(page).toHaveURL(/\/news$/);
  await expect(page).toHaveTitle('News · MarketMind');
  await page.getByLabel('NSE-linked stories').uncheck();   // T-1097: the default view is NSE-linked; unticked is the unfiltered India feed
  await expect(page.getByText('Markets open higher on broad buying', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Load more stories' }).click();
  await expect(page.locator('[data-testid="news-story"]').getByText('Banking stocks lead the afternoon session', { exact: true })).toBeAttached();

  const request = page.waitForRequest((candidate) => candidate.url().includes('/mia-backend/server/news?'));
  await page.getByRole('button', { name: 'Refresh news' }).click();
  const newsRequest = await request;
  const params = new URL(newsRequest.url()).searchParams;
  expect(params.get('region')).toBe('ALL');
  expect(params.get('large_only')).toBe('false');
  expect(params.get('min_sources')).toBe('1');
});

test('backtesting flow can run a strategy and show results', async ({ page }) => {
  await mockServerApi(page);
  await page.goto('/backtesting?tab=run');   // T-1403 P6: the run form is Backtest › Run a test
  await expect(page).toHaveTitle('Backtest · Run a test · MarketMind');
  await expect(page.getByRole('form', { name: 'Run a backtest' })).toBeVisible();
  await page.getByLabel('Backtest symbol').fill('RELIANCE');
  await page.getByLabel('Start date').fill('2026-01-01');
  await page.getByLabel('End date').fill('2026-10-01');
  await expect(page.getByText('Recent run')).toBeVisible();

  await page.getByRole('button', { name: 'Run backtest' }).click();
  await expect(page.getByText('Latest run')).toBeVisible();
  await expect(page.getByRole('region', {name: 'Backtest result'})).toContainText('1.58');
});

test('old /chat links go to the in-app News › Knowledge page (T-1225: the AIAD web app is retired)', async ({ page }) => {
  const response = await page.request.get('/chat?symbol=RELIANCE', { maxRedirects: 0 });
  expect([307, 308]).toContain(response.status());
  const location = new URL(response.headers()['location'], 'http://x');
  expect(location.pathname).toBe('/news');   // T-1403: News › Knowledge
  expect(location.searchParams.get('tab')).toBe('knowledge');
  expect(location.searchParams.get('symbol')).toBe('RELIANCE');   // the old link's query is kept
});
