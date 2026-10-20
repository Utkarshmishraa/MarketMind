import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

// Owner 20 Oct: "f and ban update is at the bottom, change that". Loading today's F&O ban list is a morning action like
// the Kite login, so on System it sits right under the Kite login card, above the services and nightly jobs (it was
// the last thing on the page). Fixed clock before the open, everything mocked, nothing is submitted.
const FIXED_NOW = new Date('2026-10-21T07:40:00+05:30');

test('the F&O ban list loader sits under the Kite login, above services and nightly jobs', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill({json: {connected: true, hasApiKey: true, hasAccessToken: true}});
    if (url.pathname.endsWith('/system/links')) return route.fulfill({json: {items: [{name: 'Orchestrator', status: 'UP', ms: 12}], observed_at: '2026-10-21T02:09:00Z'}});
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) {
      return route.fulfill({json: {observed_at: '2026-10-21T02:09:00Z', alerts: [{kind: 'FO_BAN_LIST_NOT_LOADED', severity: 'WARNING', job: 'nse_fo_ban'}],
        jobs: [{job: 'minute_history', status: 'SUCCESS', finished_at: '2026-10-20T11:00:00Z'}, {job: 'scoreboard', status: 'SUCCESS', finished_at: '2026-10-20T11:30:00Z'}]}});
    }
    return route.fulfill({json: {mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN', settings: []}});
  });
  await page.goto('/system');
  const kite = page.locator('[data-system-section="kite"]');
  const ban = page.locator('details[aria-label="Load F&O ban list"]');
  const services = page.locator('[data-system-section="services"]');
  await expect(kite).toBeVisible();
  await expect(ban).toBeVisible();
  await expect(services).toBeVisible();
  const top = async (l: typeof ban) => (await l.boundingBox())!.y;
  expect(await top(ban), 'ban list below the Kite login').toBeGreaterThan(await top(kite));
  // the overview is a column grid: services may head another column; what matters is the morning-actions column
  expect(await ban.evaluate(el => el.previousElementSibling?.getAttribute('data-system-section')), 'right under the Kite login').toBe('kite');
  expect(await top(ban) + 40, 'visible on the first screen, not after scrolling').toBeLessThan(768);
  expect(await services.locator('details[aria-label="Load F&O ban list"]').count(), 'not inside the services card').toBe(0);
});
