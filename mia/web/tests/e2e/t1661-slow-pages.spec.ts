import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';

// T-1661 dev perf capture (owner 24 Oct: "capture this automatically"). SIMULATED board and reads, fixed clock.
// 1. System › Health draws the board's `slow` section as the "Slow pages and APIs" card, worst first, in plain words,
//    and draws no card when the capture is off. Fails on the old code (no such card).
// 2. The page-timing beacon (lib/page-timing.js) sends one page_timing event per view with read paths only (no query
//    value), and a view spent in a hidden tab sends nothing (T-586) and is dropped. Fails on the old code (no event).

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const item = (kind: string, id: string, text: string, incident: boolean, ratio: number) => ({kind, id, text, incident, ratio,
  label: kind === 'page' ? 'Options' : 'x', budget_ms: 2000, over_recent: incident, over_day: true,
  recent: {n: 5, requests: 5, p50_ms: 6400, p95_ms: 6500}, day: {n: 9, requests: 9, p50_ms: 5100, p95_ms: 6500}});
const SLOW = {schema: 'mm.operations_slow.v1', enabled: true, computed_at: BOARD_AT, windows: {short_minutes: 15, long_hours: 24},
  samples: {page_views_recent: 5, page_views_day: 40, api_requests_day: 5200}, incidents: 2, items: [
    item('page', '/market-insight', 'Options takes 6.5 s to finish (budget 2.0 s); slowest read: ATM signals 1.5 s · last 15 min, 5 page views', true, 3.25),
    item('api', 'INSIGHT_DATA /api/market/quotes', 'Market data: Quotes answers in 1.2 s (budget 500 ms) · last 15 min, 25 requests (service 15, browser 10)', true, 2.4),
    item('read', '/api/news', 'News read takes 900 ms (budget 500 ms) · last 24 h, 12 reads', false, 1.8),
  ]};

async function mockSystem(page: Page, slow: unknown, perfCapture = true) {
  const app = new URL(BASE_URL).origin;
  const events: {at: number; body: any[]}[] = [];
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (isConfigContext(url)) return route.fallback();   // the shared config/context fixture (support/test.ts)
    // the switch (deploy/ops.conf PERF_CAPTURE_ENABLED) as this web server reports it
    if (url.pathname === SHELL_MACHINE_PATH) {
      const real = await route.fetch();
      return route.fulfill({response: real, json: {...(await real.json()), perfCapture}});
    }
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && !url.pathname.startsWith('/api/')) return route.continue();
    if (url.pathname.endsWith('/api/operations/events') && request.method() === 'POST') {
      const body = JSON.parse(request.postData() || '[]');
      events.push({at: Date.now(), body: Array.isArray(body) ? body : [body]});
      return route.fulfill(json({status: 'accepted'}));
    }
    if (request.method() !== 'GET') return route.abort();
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill(json({...BOARD_AI_ON, ...(slow ? {slow} : {})}));
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasCredentials: true}));
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({observed_at: BOARD_AT, alerts: [], jobs: []}));
    return route.fulfill(json({schema: 'SIMULATED', observed_at: BOARD_AT, items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
  return events;
}

const timings = (events: {body: any[]}[]) => events.flatMap(e => e.body).filter(e => e.event === 'page_timing');

test('T-1661 System lists slow pages and APIs worst first in plain words', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await mockSystem(page, SLOW);
  await page.goto('/system?view=services');
  const card = page.locator('[data-card="slow"]');
  await expect(card).toContainText('Slow pages and APIs', {timeout: 30_000});
  await expect(card).toContainText('incident');
  const rows = card.locator('[data-slow]');
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toHaveText(/^Options takes 6\.5 s to finish \(budget 2\.0 s\); slowest read: ATM signals 1\.5 s/);
  await expect(rows.nth(0)).toHaveAttribute('data-incident', 'true');
  await expect(rows.nth(1)).toContainText('Market data: Quotes answers in 1.2 s');
  await expect(rows.nth(2)).toHaveAttribute('data-incident', 'false');
});

test('T-1661 no Slow pages card when the capture is off', async ({page}) => {
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await mockSystem(page, {schema: 'mm.operations_slow.v1', enabled: false, items: [], incidents: 0});
  await page.goto('/system?view=services');
  await expect(page.locator('[data-card="svc-decisions"]')).toBeVisible({timeout: 30_000});
  await expect(page.locator('[data-card="slow"]')).toHaveCount(0);
});

test('T-1661 the beacon sends read paths without query values', async ({page}) => {
  await page.clock.install({time: new Date(BOARD_AT)});
  const events = await mockSystem(page, null);
  await page.goto('/system');
  await page.clock.runFor(500);                     // first paint -> the beacon loads
  await page.evaluate(() => fetch('/mia-backend/orchestrator/api/orchestrator/picks?token=SIMULATED-SECRET&symbol=NIFTY#x'));
  await page.clock.runFor(16_000);                  // past minObserveMs and one telemetry flush (5 s)
  await expect.poll(() => timings(events).length, {timeout: 15_000}).toBeGreaterThan(0);
  const [view] = timings(events);
  expect(view.service).toBe('CLIENT');
  expect(view.data.page).toBe('/system');
  expect(view.data.view).toBe('load');
  expect(view.data.reads.map((r: any) => r.path)).toContain('/mia-backend/orchestrator/api/orchestrator/picks');
  const sent = JSON.stringify(events.map(e => e.body));
  expect(sent).not.toContain('SIMULATED-SECRET');
  expect(sent).not.toContain('symbol=NIFTY');
  for (const read of view.data.reads) expect(read.path).not.toMatch(/[?#]/);
});

test('T-1661 the switch off loads no beacon and sends no page timing', async ({page}) => {
  await page.clock.install({time: new Date(BOARD_AT)});
  const events = await mockSystem(page, null, false);
  await page.goto('/system?view=services');
  await page.clock.runFor(500);
  await page.evaluate(() => fetch('/mia-backend/orchestrator/api/orchestrator/picks'));
  await page.clock.runFor(16_000);
  expect(timings(events)).toEqual([]);
});

test('T-1661 a hidden tab sends nothing and its view is dropped', async ({page}) => {
  await page.addInitScript(() => {
    let hidden = false;
    Object.defineProperty(Document.prototype, 'hidden', {configurable: true, get: () => hidden});
    Object.defineProperty(Document.prototype, 'visibilityState', {configurable: true, get: () => (hidden ? 'hidden' : 'visible')});
    (window as any).__setHidden = (h: boolean) => { hidden = h; document.dispatchEvent(new Event('visibilitychange')); };
  });
  await page.clock.install({time: new Date(BOARD_AT)});
  const events = await mockSystem(page, null);
  await page.goto('/system?view=services');
  await page.clock.runFor(500);
  await page.evaluate(() => (window as any).__setHidden(true));
  const hiddenFrom = events.length;
  await page.evaluate(() => fetch('/mia-backend/orchestrator/api/orchestrator/picks?token=SIMULATED-SECRET'));
  await page.clock.runFor(20_000);                  // four flush periods and past maxObserve for nothing to be sent
  expect(events.length).toBe(hiddenFrom);
  await page.evaluate(() => (window as any).__setHidden(false));
  await page.clock.runFor(6_000);                   // the next visible flush
  expect(timings(events).filter(e => e.data.view === 'load')).toEqual([]);
});
