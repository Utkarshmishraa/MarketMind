import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_ON, BOARD_AT, NEWS_BODY} from './support/ops-board-fixture';

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockNews(page: Page) {
  const app = new URL(BASE_URL).origin;
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && (!url.pathname.startsWith('/api/') || url.pathname === '/api/shell/context')) return route.continue();
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill(json(BOARD_AI_ON));
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasCredentials: true}));
    if (url.pathname.endsWith('/news')) return route.fulfill(json(NEWS_BODY));
    return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'unmocked request'})});
  });
}

test('T-1097 News defaults to India and NSE-linked stories; Global stays one click away', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mockNews(page);
  await page.goto('/ai/news');

  const region = page.getByLabel('Region');
  const linked = page.getByLabel('NSE-linked stories');
  await expect(region).toHaveValue('IN');
  await expect(linked).toBeChecked();
  const stories = page.locator('article:has([data-testid="news-story"]) h3');
  await expect(stories).toHaveText(['RELIANCE · name match · Rates and currency update (fixture)']);
  const heading = stories.first();
  const order = await heading.evaluate(node => {
    const text = node.textContent || '';
    return [text.indexOf('RELIANCE'), text.indexOf('Rates and currency update')];
  });
  expect(order[0]).toBeGreaterThanOrEqual(0);
  expect(order[0]).toBeLessThan(order[1]);

  await region.selectOption('Global');
  await expect(linked).not.toBeChecked();
  await expect(stories).toHaveText([
    'Oil inventories (fixture)',
    'Global markets steady (fixture)',
  ]);
});
