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

// T-3181 root cause (flaky on a loaded machine): the reloaded page's HTML names the chunk in its own script tag. When that tag
// failed before webpack started, webpack found the dead tag, waited on it, and only its own 120 s timeout raised the error. Here
// the order is forced: webpack's runtime is held until the browser reports the chunk failed.
test('a chunk that fails before webpack starts reaches the card without the 120 s wait', async ({page}) => {
  await mockShell(page);
  const seen = countLoads(page);
  await page.route(NEWS_CHUNK, route => route.abort());
  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  await expect(page.getByRole('navigation', {name: 'Pages'})).toBeVisible();
  let chunkFailed: () => void = () => {};
  const failed = new Promise<void>(resolve => { chunkFailed = resolve; });
  page.on('requestfailed', request => {
    if (seen.loads >= 2 && request.url().includes('/chunks/app/news/')) chunkFailed();
  });
  await page.route('**/_next/static/chunks/webpack-*.js', async route => {
    if (seen.loads >= 2) await failed;
    await route.fallback();
  });
  await openNews(page);
  await expect(page.getByTestId('crash-try-again')).toBeVisible({timeout: 30000});
  expect(seen.loads).toBe(2);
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
