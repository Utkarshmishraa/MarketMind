import { expect, test } from './support/test';

// T-807: publication ages must not depend on when the worker reaches these fixtures.
test.beforeEach(async ({page}) => {
  await page.clock.setFixedTime(new Date('2026-10-09T15:01:00Z'));
});

test('news cards identify the feed and explain that labels are keyword matches', async ({ page }) => {
  await page.route('**/news?**', (route) => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({
      items: [{
        id: 'news-label-fixture',
        title: 'Rates and currency update',
        url: 'https://publisher.test/rates',
        source: 'Google News RSS | The Economic Times',
        publishedAt: '2026-10-09T06:30:00Z',
        region: 'IN',
        description: 'A news report used to verify visible source labels.',
        tickers: ['RELIANCE'],
        indiaImpact: [{
          channel: 'Rates / currency / capital flows',
          interpretation: 'Global rates may affect the rupee and foreign flows.',
        }],
        verification: { sourceCount: 3 },
      }],
      total: 1,
      page: { hasMore: false, nextOffset: null },
      ingestion: { sourceCount: 4, activeSources: 7, sourcesCompleted: 7, refreshing: false },
      fetchedAt: '2026-10-09T06:31:00Z',
    }),
  }));

  await page.goto('/ai/news');   // T-1223: News lives under AI
  await expect(page.getByText('The Economic Times · via Google News RSS', { exact: true })).toBeVisible();
  await expect(page.getByText('4 of 7 feeds responded')).toBeVisible();
  await expect(page.getByText('Reported by 3 outlets (not fact verification)', { exact: true })).toBeVisible();
  await expect(page.getByText('RELIANCE · name match', { exact: true })).toBeVisible();
  await page.getByText('Summary & India context', { exact: true }).click();
  await expect(page.getByText('MarketMind keyword rule · possible channel: Rates / currency / capital flows · not proven cause.', { exact: true }))
    .toBeVisible();
});

test('T-664 news stories sort by publication time, with undated stories last', async ({page}) => {
  await page.route('**/news?**', route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({items: [
      {id: 'old', title: 'Older report', url: 'https://publisher.test/old', source: 'Wire | Publisher', publishedAt: '2026-10-08T09:00:00Z', verification: {sourceCount: 4}},
      {id: 'middle', title: 'Middle report', url: 'https://publisher.test/middle', source: 'Wire | Publisher', publishedAt: '2026-10-09T10:00:00Z', verification: {sourceCount: 1}},
      {id: 'new', title: 'New report', url: 'https://publisher.test/new', source: 'Wire | Publisher', publishedAt: '2026-10-09T14:00:00Z', indiaImpact: [{channel: 'rates', interpretation: 'fixture'}], verification: {sourceCount: 1}},
      {id: 'newest', title: 'Newest report', url: 'https://publisher.test/newest', source: 'Wire | Publisher', publishedAt: '2026-10-09T15:00:00Z', indiaImpact: [{channel: 'rates', interpretation: 'fixture'}], verification: {sourceCount: 1}},
      {id: 'undated', title: 'Undated report', url: 'https://publisher.test/undated', source: 'Wire | Publisher', verification: {sourceCount: 1}},
    ], total: 5, page: {hasMore: false, nextOffset: null}, ingestion: {sourceCount: 1, activeSources: 1, sourcesCompleted: 1, refreshing: false}, fetchedAt: '2026-10-09T15:01:00Z'}),
  }));
  await page.goto('/ai/news');   // T-1223: News lives under AI
  await page.getByLabel('Region').selectOption('All');   // T-1097: the default view is India + NSE-linked; this checks the sort of all stories
  // T-1223: story cards (pinned first, then the feed), not the Feed status / Knowledge cards beside them
  await expect(page.locator('article:has([data-testid="news-story"]) h3'))
    .toHaveText(['Newest report', 'New report', 'Middle report', 'Older report', 'Undated report']);
});
