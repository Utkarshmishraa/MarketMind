import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {expectBelow} from './support/layout-relations';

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
  await page.goto('/system?view=services');
  // T-1403: the ban-list loader is in the Health page's first card ("Kite and ban list"), right under the Kite login
  const kite = page.locator('[data-system-section="kite"]');
  const ban = page.locator('details[aria-label="Load F&O ban list"]');
  const jobs = page.locator('[data-card="jobs"]');
  await expect(kite).toBeVisible();
  await expect(ban).toBeVisible();
  await expect(jobs).toBeVisible();
  const top = async (l: typeof ban) => (await l.boundingBox())!.y;
  await expectBelow(ban, kite, 'ban list below the Kite login');
  expect(await ban.evaluate(el => el.previousElementSibling?.getAttribute('data-system-section')), 'right under the Kite login').toBe('kite');
  expect(await top(ban) + 40, 'visible on the first screen, not after scrolling').toBeLessThan(768);
  expect(await jobs.locator('details[aria-label="Load F&O ban list"]').count(), 'not inside the jobs card').toBe(0);
});

// T-1143 (owner 20 Oct: "keep check if we are not hitting limit on kite api"): System shows each Kite REST family against
// its documented limit from the shared limiter's counts. SIMULATED near-limit reading; fails before T-1143 (no card).
test('T-1143 System shows Kite API use per family and flags a family near its limit', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  const appOrigin = new URL(BASE_URL).origin;
  const fam = (status: string, pct: number, peak: number) => ({status, limit_per_second: 1, target_per_second: 0.8,
    last_minute: {requests: 51, per_second: pct / 100, percent_of_limit: pct, longest_wait_s: 4},
    busiest_minute_last_hour: {requests: 54, per_second: peak / 100, percent_of_limit: peak}});
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    // T-1403: the limiter counts come with the operations board header (the same market_data_requests body)
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill({json: {schema: 'mm.operations_board.v1', computed_at: FIXED_NOW.toISOString(), cards: [], ai: {state: 'UNAVAILABLE'},
      header: {overall: 'OK', degrading: [], incidents_today: {count: 0}, watchdog: {}, kite_usage: {status: 'NEAR_LIMIT',
        families: {quote: fam('NEAR_LIMIT', 85, 90), historical: fam('OK', 10, 40), other: fam('OK', 2, 5)}}}}});
    return route.fulfill({json: {mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN', settings: [], jobs: [], alerts: []}});
  });
  await page.goto('/system?view=services');
  await page.locator('[data-kpi="kiteuse"]').click();   // T-1403: the per-family rows are the drawer of the Kite API use KPI
  const card = page.getByTestId('kite-usage');
  await expect(card).toHaveAttribute('data-status', 'NEAR_LIMIT');
  await expect(card).toContainText('Kite API near its limit');
  const quotes = card.locator('[data-family="quote"]');
  await expect(quotes).toContainText('85% now · peak 90%');
  await expect(quotes).toHaveAttribute('title', /waited up to 4 s/);
  await expect(card.locator('[data-row]')).toHaveCount(3);
});

