import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import {shellSettled} from './support/visual';

async function mockReadOnlyBackends(page: import('@playwright/test').Page) {
  const app = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) {
      if (url.pathname.endsWith('/api/operations/events')) return route.fulfill({status: 204});
      return route.abort();
    }
    if (url.origin === app.origin && (['/session', '/settings', '/system', '/development', '/ai/news'].includes(url.pathname) || url.pathname.startsWith('/_next/') || url.pathname === '/favicon.ico')) {
      return route.continue();
    }
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill({json: {...BOARD_AI_ON, computed_at: '2026-10-08T06:11:00Z'}});
    if (url.pathname.endsWith('/news')) {
      const items = Array.from({length: 18}, (_, index) => ({id: `fixture-news-${index + 1}`, title: `Market update ${index + 1}: NIFTY and rate context`,
        description: 'Fixture headline summary with context for the page fit check.', url: `https://example.invalid/news/${index + 1}`,
        source: `Fixture wire ${index + 1}`, publisher: `Publisher ${index + 1}`, region: 'IN', publishedAt: '2026-10-08T06:11:00Z',   // the server's region code (market_feed.py); T-1097 filters on it
       
        tickers: index === 0 ? ['NIFTY'] : [], indiaImpact: index < 2 ? [{channel: 'rates', interpretation: 'Context only; not a trade call.'}] : []}));
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items, total: 18,
        page: {nextOffset: 18, hasMore: false}, fetchedAt: '2026-10-08T06:11:00Z', ingestion: {sourceCount: 3, refreshing: false}})});
    }
    if (url.pathname.endsWith('/development/board')) {
      const states = ['TODO', 'IN PROGRESS', 'IN REVIEW', 'READY TO DEPLOY', 'BLOCKED', 'DONE', 'UNKNOWN'];
      const items = states.flatMap(state => Array.from({length: 6}, (_, index) => ({id: `${state.replaceAll(' ', '-')}-${index + 1}`,
        title: `${state} task ${index + 1}`, owner: 'Claude', reviewer: 'Codex', priority: 'P2', state,
        category: 'TASK', reported_status: 'Fixture status. Review pending.', scope: 'Mock board row for containment.'})));
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items, task_count: items.length,
        done_count: 6, source: 'fixture', updated_at: '2026-10-08T06:11:00Z', completion_basis: 'fixture'})});
    }
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
      generated_at: '2026-10-08T06:11:00Z', settings: [{key: 'MARKET_DATA_MODE', value: 'SIMULATED', group: 'Market data'}]})});
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({
      observed_at: '2026-10-08T06:11:00Z', jobs: [], alerts: [{kind: 'BACKTEST_RESULTS_STALE', severity: 'WARNING', summary: 'Backtest results are from 7 Oct 2026'}]})});
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'})});
  });
}

test('T-1286 System combines platform operations, readiness, jobs, and settings at 1366x768 @visual', async ({page}, info) => {
  const pageErrors: string[] = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  // T-1143: a fixed Kite API use reading (SIMULATED), so the capture never depends on when that read settles
  const fam = (pct: number) => ({status: 'OK', limit_per_second: 1, target_per_second: 0.8, last_minute: {requests: 6, per_second: pct / 100, percent_of_limit: pct, longest_wait_s: 0},
    busiest_minute_last_hour: {requests: 12, per_second: pct / 50, percent_of_limit: pct * 2}});
  await page.route('**/api/operations/summary', route => route.fulfill({json: {market_data_requests: {status: 'OK', families: {quote: fam(10), historical: fam(4), other: fam(1)}}}}));
  await page.goto('/system');
  await expect(page.getByTestId('kite-usage')).toHaveAttribute('data-status', 'OK');
  const root = page.locator('[data-system-page]');
  await expect(root).toBeVisible();
  await expect(root.getByRole('heading', {name: 'Health and readiness'})).toBeVisible();
  await expect(root.getByRole('heading', {name: 'Platform operations'})).toBeVisible();
  await expect(root.getByRole('heading', {name: 'Nightly jobs and research scans'})).toBeVisible();
  await expect(root.getByRole('heading', {name: 'Settings'})).toBeVisible();
  await expect(root.getByText('Today\'s checks')).toBeVisible();
  const platform = root.getByRole('group', {name: 'Platform service cards'});
  await expect(platform.locator('[data-testid^="system-card-"]')).toHaveCount(7);
  await expect(platform.getByTestId('system-card-market-data')).toHaveAttribute('data-degrading', 'true');
  await expect(page.getByTestId('board-kite')).toContainText('NEAR LIMIT');
  const jobs = root.locator('[data-system-section="jobs"]');
  await expect(jobs, 'nightly jobs stay on the System page').toHaveAttribute('open', '');
  await expect(jobs).toContainText('Backtest results are from 7 Oct 2026');
  expect(pageErrors, 'System renders without browser errors').toEqual([]);
  await page.evaluate(() => document.querySelectorAll('nextjs-portal').forEach(node => node.remove()));
  const bounds = await page.evaluate(() => {
    const root = document.querySelector('[data-system-page]') as HTMLElement;
    const box = root.getBoundingClientRect();
    return {documentHeight: document.documentElement.scrollHeight, bottom: box.bottom,
      scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'System has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'System root fits below the shell').toBeLessThanOrEqual(769);
  // T-1075 (owner 19 Oct: "not able to scroll ... data down there"): System has more data than one screen (14 jobs,
  // seven platform services plus readiness and settings); the old one-screen rule was met by cutting cards off. The page scrolls inside its
  // own root (never the document); reaching the last row is guarded by t1068-system-kite-login.spec.ts T-1075.
  await shellSettled(page);
  await expect(page).toHaveScreenshot('system-page-one-screen-1366x768.png', {fullPage: false, mask: [page.getByTestId('marketmind-version')]});
  await info.attach('system-page-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

test('T-629 Development keeps board counts visible and long columns collapsed at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/development');
  const root = page.getByRole('heading', {name: 'Development board'}).locator('xpath=ancestor::main[1]');
  await expect(root).toBeVisible();
  await expect(root.getByText('42 matching tasks/reviews')).toBeVisible();
  // owner 21 Oct 2026: the target architecture is one click away above the board, and the app serves the diagrams
  const arch = root.getByTestId('dev-architecture');
  await expect(arch.getByRole('link', {name: '1 System'})).toHaveAttribute('href', '/architecture/01-system-architecture.png');
  const image = await page.request.get('/architecture/01-system-architecture.png');
  expect(image.status()).toBe(200);
  expect(image.headers()['content-type']).toContain('image/png');
  const todo = root.getByRole('region', {name: 'TODO'});
  await expect(todo.locator(':scope > button')).toHaveCount(2);
  const more = todo.locator('details');
  await expect(more).toContainText('Show 4 more');
  await expect(more).not.toHaveAttribute('open', '');
  await more.locator('summary').click();
  await expect(more.locator('button')).toHaveCount(4);
  const bounds = await page.evaluate(() => {
    const heading = Array.from(document.querySelectorAll('h1')).find(item => item.textContent?.includes('Development board'));
    const root = heading?.closest('main') as HTMLElement;
    return {documentHeight: document.documentElement.scrollHeight, bottom: root.getBoundingClientRect().bottom};
  });
  expect(bounds.documentHeight, 'Development has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'Development root fits below the shell').toBeLessThanOrEqual(769);
  await more.locator('summary').click();
  await todo.evaluate(element => { element.scrollTop = 0; });
  await shellSettled(page);
  await expect(page).toHaveScreenshot('development-board-one-screen-1366x768.png', {fullPage: false, mask: [page.getByTestId('marketmind-version')]});
  await info.attach('development-board-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

test('T-629 News keeps filters and the newest fixture story on one screen at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/ai/news');
  const root = page.getByRole('heading', {name: 'News'}).locator('xpath=ancestor::main[1]');
  await expect(root).toBeVisible();
  await expect(root.getByLabel('Publication window')).toBeVisible();
  await expect(root.getByRole('region', {name: 'News feed'})).toBeVisible();
  await expect(root.getByRole('link', {name: 'Market update 1: NIFTY and rate context', exact: true})).toBeVisible();
  const bounds = await page.evaluate(() => {
    const heading = Array.from(document.querySelectorAll('h1')).find(item => item.textContent?.trim() === 'News');   // T-1011: one name per page
    const root = heading?.closest('main') as HTMLElement;
    return {documentHeight: document.documentElement.scrollHeight, bottom: root.getBoundingClientRect().bottom,
      scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'News has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'News root fits below the shell').toBeLessThanOrEqual(769);
  expect(bounds.scrollHeight, 'News root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
  await shellSettled(page);
  await expect(page).toHaveScreenshot('market-news-one-screen-1366x768.png', {fullPage: false, mask: [page.getByTestId('marketmind-version')]});
  await info.attach('market-news-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});
