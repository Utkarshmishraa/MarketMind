import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_OFF, BOARD_AI_ON, BOARD_AT, NEWS_BODY} from './support/ops-board-fixture';

// T-1223 (owner 22 Oct 2026): "News was supposed to move out of Trades and be kept with the AI system to build on it
// using RAG." News lives at /ai/news (old /news links redirect), under the AI tab, with a Knowledge (RAG) card; while AI
// is off the stored headlines still show, labelled STALE. SIMULATED fixtures only; anything unmocked is refused; clock
// fixed to Thursday 22 Oct 2026, 11:00 IST. Fails on the old app: /ai/news did not exist and /news was a trading tab.
// FUNCTIONAL: redirect, stories with their source labels, the Knowledge card from the board's ai.knowledge fields.
// UX: a trader can tell stored (STALE) headlines from a live, AI-backed feed at a glance.
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mock(page: Page, board: unknown) {
  const app = new URL(BASE_URL).origin;
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && (!url.pathname.startsWith('/api/') || url.pathname === '/api/shell/context')) return route.continue();
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill(json(board));
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasCredentials: true}));
    if (url.pathname.endsWith('/news')) return route.fulfill(json(NEWS_BODY));
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
}

test('T-1223 / T-1403 old /ai/news links land on /news, the News page of the one header, with its Knowledge tab', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page, BOARD_AI_ON);
  await page.goto('/ai/news');
  await expect(page).toHaveURL(/\/news$/);
  await expect(page).toHaveTitle('News · MarketMind');
  await expect(page.getByRole('heading', {name: 'News', level: 1, exact: true})).toHaveCount(1);
  const pages = page.getByRole('navigation', {name: 'Pages'});
  await expect(pages.getByRole('link', {name: 'News', exact: true})).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Stories'})).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Knowledge'})).toHaveAttribute('href', '/news?tab=knowledge');
  await expect(page.getByRole('navigation', {name: 'AI pages'})).toHaveCount(0);   // the old AI tabs are retired
});

for (const [name, size] of [['desktop', {width: 1366, height: 768}], ['phone', {width: 390, height: 844}]] as const) {
  test(`T-1223 News renders stories with their labels; knowledge is its own tab (${name})`, async ({page}) => {
    await page.setViewportSize(size);
    await mock(page, BOARD_AI_ON);
    await page.goto('/news');
    const feed = page.getByRole('region', {name: 'News feed'});
    await expect(feed.locator('article:has([data-testid="news-story"]) h3'))
      .toHaveText(['RELIANCE · name match · Rates and currency update (fixture)']);
    await expect(feed.getByText('The Economic Times · via Google News RSS', {exact: true})).toBeVisible();
    await expect(feed.getByText('RELIANCE · name match', {exact: true})).toBeVisible();
    await expect(page.locator('#news-feed')).toContainText('4 of 7 feeds responded');
    await expect(page.getByTestId('news-feed-state')).toHaveAttribute('data-ai', 'on');
    await expect(page.locator('#news-feed [data-state="STALE"]')).toHaveCount(0);
    await expect(page.getByTestId('knowledge-card')).toHaveCount(0);   // T-1403: News › Knowledge (t1394-ai.spec.ts)
    await page.getByLabel('Region').selectOption('Global');
    await expect(page.getByLabel('NSE-linked stories')).not.toBeChecked();
    await expect(feed.locator('article:has([data-testid="news-story"]) h3'))
      .toHaveText(['Oil inventories (fixture)', 'Global markets steady (fixture)']);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'no sideways scroll').toBe(true);
  });
}

test('T-1223 while AI is off the stored headlines show, labelled STALE, and Knowledge says the AI is off', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page, BOARD_AI_OFF);
  await page.goto('/news');
  const feed = page.getByRole('region', {name: 'News feed'});
  await expect(feed.locator('article:has([data-testid="news-story"])')).toHaveCount(1);
  await expect(page.getByTestId('news-feed-state')).toHaveAttribute('data-ai', 'off');
  const stale = page.locator('#news-feed [data-state="STALE"]');
  await expect(stale).toBeVisible();
  await expect(stale).toContainText('Stored headlines');
  await expect(page.locator('#news-feed')).toContainText('AI is off (on demand; trading never waits on it)');
  await page.goto('/news?tab=knowledge');
  await expect(page.locator('[data-card="read"]')).toHaveAttribute('data-state', 'na');
  await expect(page.locator('[data-ai-label="off"]')).toHaveText('AI is off (on demand)');
});
