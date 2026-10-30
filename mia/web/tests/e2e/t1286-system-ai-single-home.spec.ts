import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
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
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && (!url.pathname.startsWith('/api/') || url.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(url)) return route.fallback();
    if (url.pathname.endsWith('/api/operations/board')) { boardReads += 1; return route.fulfill(json(BOARD_AI_ON)); }
    if (url.pathname.endsWith('/system/links')) { retiredProbeReads += 1; return route.fulfill(json({items: []})); }
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasCredentials: true}));
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({observed_at: BOARD_AT, alerts: [], jobs: []}));
    // T-2153: a healthy Data collection read (SIMULATED); it is information, so it never takes a service card's place
    if (url.pathname.endsWith('/api/operations/data-collection')) return route.fulfill(json({level: 'ok', headline: 'Every dataset is complete (SIMULATED)',
      datasets: [], computed_at: BOARD_AT}));
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) return route.fulfill(json({generated_at: BOARD_AT, settings: []}));
    return route.fulfill(json({schema: 'SIMULATED', observed_at: BOARD_AT, items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
  return () => ({boardReads, retiredProbeReads});
}

test('T-1286 System owns the operations header and seven non-AI service cards', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const reads = await mockPlatform(page);
  await page.goto('/system?view=services');

  // T-1403: the header tiles became System › Health KPIs (Overall, Kite API use, Incidents today); the Watchdog is the
  // drawer of Overall; one card per service from the board, with its server-given name and data age
  await expect(page.locator('[data-kpi="overall"]')).toContainText('Slow');
  await expect(page.locator('[data-kpi="kiteuse"]')).toContainText('Near limit');
  await expect(page.locator('[data-kpi="incidents"]')).toContainText('2');
  for (const id of PLATFORM) await expect(page.getByTestId(`system-card-${id}`)).toBeVisible();
  await expect(page.getByTestId('system-card-market-data')).toContainText('data 95 s old');
  await expect(page.locator('[data-testid^="system-card-"]')).toHaveCount(PLATFORM.length);
  await expect(page.getByTestId('system-card-ai')).toHaveCount(0);
  await expect(page.locator('[data-card="jobs"]')).toBeVisible();
  await page.locator('[data-kpi="overall"]').click();
  await expect(page.getByTestId('board-watchdog')).toContainText('checked 40 s ago');
  await page.keyboard.press('Escape');
  expect(reads().boardReads).toBe(1);
  expect(reads().retiredProbeReads).toBe(0);
});

test('T-1286 / T-1403 System › AI owns only the AI figures, with News › Knowledge one tab away', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const reads = await mockPlatform(page);
  await page.goto('/ai');   // T-1403: redirects to System › AI

  await expect(page).toHaveURL(/\/system\?tab=ai$/);
  await expect(page.locator('[data-card="start"]').getByRole('status')).toHaveCount(1);
  await expect(page.locator('[data-testid^="system-card-"]')).toHaveCount(0);
  for (const id of PLATFORM) await expect(page.getByTestId(`system-card-${id}`)).toHaveCount(0);
  await expect(page.getByTestId('board-overall')).toHaveCount(0);
  await expect(page.getByTestId('board-kite')).toHaveCount(0);
  await expect(page.locator('[data-card="start"]').getByRole('button', {name: 'Start AI'})).toBeVisible();
  await expect(page.locator('[data-kpi="p95"]')).toContainText('6.4');
  await expect(page.locator('[data-card="tasks"]')).toContainText('Desk answers and explanations');
  await expect(page.getByTestId('knowledge-card')).toHaveCount(0);
  expect(reads().boardReads, 'the shell and System › AI share one board read').toBe(1);
  await page.goto('/news?tab=knowledge');
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Knowledge'})).toHaveAttribute('aria-current', 'page');
});
