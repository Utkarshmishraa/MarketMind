import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const PLATFORM = ['decisions', 'live-signals', 'market-data', 'server', 'trades', 'jobs', 'web'];

async function mockPlatform(page: Page) {
  const app = new URL(BASE_URL).origin;
  let boardReads = 0;
  let retiredProbeReads = 0;
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && (!url.pathname.startsWith('/api/') || url.pathname === '/api/shell/context')) return route.continue();
    if (url.pathname.endsWith('/api/operations/board')) { boardReads += 1; return route.fulfill(json(BOARD_AI_ON)); }
    if (url.pathname.endsWith('/system/links')) { retiredProbeReads += 1; return route.fulfill(json({items: []})); }
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasCredentials: true}));
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({observed_at: BOARD_AT, alerts: [], jobs: []}));
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) return route.fulfill(json({generated_at: BOARD_AT, settings: []}));
    return route.fulfill(json({schema: 'SIMULATED', observed_at: BOARD_AT, items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
  return () => ({boardReads, retiredProbeReads});
}

test('T-1286 System owns the operations header and seven non-AI service cards', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const reads = await mockPlatform(page);
  await page.goto('/system');

  await expect(page.getByTestId('board-overall')).toContainText('DEGRADED');
  await expect(page.getByTestId('board-kite')).toContainText('NEAR LIMIT');
  await expect(page.getByTestId('board-watchdog')).toContainText('checked 40 s ago');
  await expect(page.getByTestId('board-incidents')).toContainText('2 today');
  for (const id of PLATFORM) await expect(page.getByTestId(`system-card-${id}`)).toBeVisible();
  await expect(page.locator('#system-market-data [data-state="STALE"]')).toContainText('data 95 s old');
  await expect(page.locator('[data-testid^="system-card-"]')).toHaveCount(PLATFORM.length);
  await expect(page.getByTestId('system-card-ai')).toHaveCount(0);
  await expect(page.getByRole('group', {name: 'Platform service cards'})).toBeVisible();
  await expect(page.getByText('GET /api/operations/board · as of 11:00 IST')).toBeVisible();
  await expect(page.locator('[data-system-section="jobs"]')).toBeVisible();
  await page.locator('#system-web').scrollIntoViewIfNeeded();
  await expect.poll(() => page.locator('[data-system-page]').evaluate(element => element.scrollTop)).toBeGreaterThan(0);
  expect(reads().boardReads).toBe(1);
  expect(reads().retiredProbeReads).toBe(0);
});

test('T-1286 AI owns only its service card and AI figures, with News & knowledge one tab away', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const reads = await mockPlatform(page);
  await page.goto('/ai');

  await expect(page.locator('#ai-start').getByRole('status')).toHaveCount(1);
  await expect(page.locator('[data-testid^="system-card-"]')).toHaveCount(0);
  for (const id of PLATFORM) await expect(page.getByTestId(`system-card-${id}`)).toHaveCount(0);
  await expect(page.getByTestId('board-overall')).toHaveCount(0);
  await expect(page.getByTestId('board-kite')).toHaveCount(0);
  await expect(page.locator('#ai-start').getByRole('button', {name: 'Start AI'})).toBeVisible();
  await expect(page.locator('#ai-answers')).toContainText('6.4 s');
  await expect(page.getByTestId('ai-helped').getByRole('row', {name: /alert_explain/})).toBeVisible();
  await expect(page.getByTestId('knowledge-card')).toHaveCount(0);
  await expect(page.getByRole('navigation', {name: 'AI pages'}).getByRole('link', {name: 'News & knowledge'})).toHaveAttribute('href', '/ai/news');
  expect(reads().boardReads).toBe(1);
});
