// T-3133: the real App Router path of a tab open across a release: the next page's chunk cannot be fetched. It must reach
// app/error.jsx, reload once, and never show Next's bare "Application error" line. The reload-and-flag rules themselves are in Vitest.
import type {Page} from '@playwright/test';
import {expect, test} from './support/test';
import {mockShell} from './support/shell-fixtures';

const BARE_ERROR = 'Application error: a client-side exception';
const NEWS_CHUNK = '**/_next/static/chunks/app/news/**';

/** Counts the full page loads of the main frame: 1 = the first load, 2 = the one automatic reload. */
function countLoads(page: Page) {
  const seen = {loads: 0};
  page.on('request', request => {
    if (request.isNavigationRequest() && request.frame() === page.mainFrame()) seen.loads += 1;
  });
  return seen;
}

const openNews = (page: Page) => page.getByRole('navigation', {name: 'Pages'}).getByRole('link', {name: 'News', exact: true}).click();

test('a chunk that is gone reloads the page once and the page then loads', async ({page}) => {
  await mockShell(page);
  const seen = countLoads(page);
  await page.route(NEWS_CHUNK, route => (seen.loads < 2 ? route.abort() : route.fallback()));
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  await openNews(page);
  await expect.poll(() => seen.loads).toBe(2);
  await expect(page).toHaveURL(/\/news(?:\?|$)/);
  await expect(page.getByRole('navigation', {name: 'Pages'})).toBeVisible();
  await expect(page.getByTestId('page-crash')).toHaveCount(0);
  await expect(page.locator('body')).not.toContainText(BARE_ERROR);
});

test('a chunk that stays gone reloads once, not twice, and shows the card under the header', async ({page}) => {
  await mockShell(page);
  const seen = countLoads(page);
  await page.route(NEWS_CHUNK, route => route.abort());
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  await openNews(page);
  await expect(page.getByTestId('crash-try-again')).toBeVisible({timeout: 30000});
  expect(seen.loads).toBe(2);
  await expect(page.getByTestId('crash-reload')).toBeVisible();
  await expect(page.getByRole('navigation', {name: 'Pages'})).toBeVisible();
  await expect(page.locator('body')).not.toContainText(BARE_ERROR);
});
