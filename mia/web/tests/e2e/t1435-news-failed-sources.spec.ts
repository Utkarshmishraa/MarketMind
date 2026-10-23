import {test, expect} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';

// T-1435: News › Feed read "Partial · 4 sources failed" and never said which. The drawer of the Feed KPI now lists each
// failed source: its name, the reason and when (the feed read it belongs to). SIMULATED /api/news, fixed clock.
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const FAILED = [
  {source: 'Reuters India RSS (fixture)', error: 'fetch_timeout_cancelled'},
  {source: 'Business Standard RSS (fixture)', error: 'HTTP 503 from the publisher'},
  {name: 'Moneycontrol RSS (fixture)', message: 'certificate has expired'},
  'plain text failure (fixture)',
];
const FEED = {
  items: [{id: 'rates', title: 'Rates and currency update (fixture)', url: 'https://publisher.test/rates', source: 'Wire | Publisher', region: 'IN',
    publishedAt: iso(20 * 60_000), tickers: ['RELIANCE'], verification: {sourceCount: 2}}],
  total: 1, page: {hasMore: false, nextOffset: null},
  ingestion: {sourceCount: 4, activeSources: 8, sourcesCompleted: 8, refreshing: false, errors: FAILED}, fetchedAt: iso(60_000),
};

test('T-1435 the Feed KPI drawer names every failed news source with its reason and time', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', (route) => route.fulfill(json(BOARD_AI_ON)));
  await page.route((u) => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), (route) => route.fulfill(json(FEED)));
  await page.goto('/news');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
  const feed = page.locator('[data-kpi="feed"]');
  await expect(feed).toContainText('Partial');
  await expect(feed).toContainText('4 sources failed');
  await feed.click();
  const list = page.getByTestId('news-failed-sources');
  await expect(list.locator('li')).toHaveCount(4);
  for (const [name, why] of [['Reuters India RSS (fixture)', 'timed out'],   // T-1473: fetch_timeout_cancelled in words ['Business Standard RSS (fixture)', 'HTTP 503'],
    ['Moneycontrol RSS (fixture)', 'certificate has expired'], ['News source', 'plain text failure (fixture)']]) {
    const row = list.locator('li', {hasText: why});
    await expect(row).toContainText(name);
    await expect(row, 'when the failure was read').toContainText(/\d{1,2} \w{3}, \d\d:\d\d/);
  }
  await expect(page.getByText('4 sources failed in the last read')).toBeVisible();
});
