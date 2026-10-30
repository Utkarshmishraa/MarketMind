import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_ON} from './support/ops-board-fixture';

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
    if (url.pathname.endsWith('/development/board') || url.pathname.endsWith('/development/summary')) {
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

test('T-629 Development board stays within one screen after expanding a panel at 1366x768', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/development');
  const root = page.getByRole('heading', {name: 'Development board'}).locator('xpath=ancestor::main[1]');
  const more = root.locator('[data-panel="building"] details');
  await expect(more).toBeVisible();
  await more.locator('summary').click();
  const documentHeight = await page.evaluate(() => document.documentElement.scrollHeight);
  expect(documentHeight, 'expanded Development panel does not create page-level scroll').toBeLessThanOrEqual(769);
});
