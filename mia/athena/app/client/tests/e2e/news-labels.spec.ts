import { expect, test } from '@playwright/test';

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

  await page.goto('/news');
  await expect(page.getByText('The Economic Times · via Google News RSS', { exact: true })).toBeVisible();
  await expect(page.getByText('4 of 7 feeds responded')).toBeVisible();
  await expect(page.getByText('Reported by 3 outlets (not fact verification)', { exact: true })).toBeVisible();
  await expect(page.getByText('RELIANCE · name match', { exact: true })).toBeVisible();
  await page.getByText('Summary & India context', { exact: true }).click();
  await expect(page.getByText('MarketMind keyword rule · possible channel: Rates / currency / capital flows · not proven cause.', { exact: true }))
    .toBeVisible();
});
