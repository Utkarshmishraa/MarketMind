import {test, expect} from './support/test';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH} from './support/config-context';
import {BASE_URL} from './support/env';

test.use({channel: process.platform === 'win32' ? 'chrome' : undefined});

const PAGES = [
  {name: 'Dashboard', path: '/dashboard', selector: 'main[data-page="dashboard"][data-phase]'},
  {name: 'Personal trades', path: '/personal-trades', selector: 'main[data-testid="pt-page"]'},
  {name: 'System', path: '/system', selector: 'main[data-system-page]'},
] as const;
const VIEWPORTS = [[1366, 768], [390, 844]] as const;

function json(body: unknown, status = 200) {
  return {status, contentType: 'application/json', body: JSON.stringify(body)};
}

function fixture(pathname: string): unknown {
  if (pathname.endsWith('/api/market/indices')) return {indices: [], vix: {current: null}};
  if (pathname.endsWith('/api/orchestrator/monitor')) return {as_of: '2026-10-08T11:41:58+05:30', counts: {}, queue: {items: []}, alerts: [], active: []};
  if (pathname.endsWith('/api/tracker/personal/positions')) return {items: [], day: {}, sync: {market: 'CLOSED'}};
  if (pathname.endsWith('/api/tracker/personal/trades')) return {items: [], totals: null};
  if (pathname.endsWith('/api/tracker/personal/prices')) return {items: [], quote: {state: 'SIMULATED'}};
  if (pathname.endsWith('/api/orchestrator/risk-day')) return {enforcement: 'ADVISORY', blocking: false, legs: []};
  if (pathname.endsWith('/operations/batches')) return {observed_at: '2026-10-08T11:41:58+05:30', jobs: []};
  if (pathname.endsWith('/api/orchestrator/batch/daily')) return {items: []};
  if (pathname.endsWith('/api/orchestrator/batch-health')) return {jobs: [], alerts: []};
  // T-1208: no config (the old shell context body carried none); the machine route's read-only flag
  if (pathname.endsWith(CONFIG_CONTEXT_PATH)) return {};
  if (pathname === SHELL_MACHINE_PATH) return {readOnly: false};
  return {items: [], checks: [], jobs: [], alerts: [], indices: [], status: 'SIMULATED', mode: 'SIMULATED'};
}

async function mockBackends(page: import('@playwright/test').Page) {
  const appOrigin = new URL(BASE_URL).origin;
  let releaseRequests!: () => void;
  const requestsReleased = new Promise<void>(resolve => { releaseRequests = resolve; });
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    const backend = url.origin !== appOrigin || url.pathname.startsWith('/mia-backend/')
      || url.pathname.startsWith('/api/');
    if (!backend) return route.fallback();
    if (request.method() !== 'GET') return route.abort();
    await requestsReleased;
    return route.fulfill(json(fixture(url.pathname)));
  });
  return releaseRequests;
}

for (const pageSpec of PAGES) {
  for (const [width, height] of VIEWPORTS) {
    test(`T-663 ${pageSpec.name} settles without layout shift at ${width}x${height}`, async ({page}) => {
      await page.setViewportSize({width, height});
      await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
      await page.addInitScript(() => {
        (window as any).__t663Cls = 0;
        (window as any).__t663Shifts = [];
        try {
          new PerformanceObserver(list => {
            for (const entry of list.getEntries() as any[]) {
              if (!entry.hadRecentInput) {
                (window as any).__t663Cls += entry.value;
                (window as any).__t663Shifts.push({value: entry.value, sources: entry.sources?.map((source: any) => ({
                  node: source.node?.outerHTML?.slice(0, 350), previous: source.previousRect, current: source.currentRect,
                }))});
              }
            }
          }).observe({type: 'layout-shift', buffered: true});
        } catch { /* Chromium supports the API; keep a safe fallback for other engines. */ }
      });
      const releaseRequests = await mockBackends(page);
      await page.goto(pageSpec.path, {waitUntil: 'domcontentloaded'});
      await expect(page.locator(pageSpec.selector)).toBeVisible();
      await page.waitForTimeout(100);
      releaseRequests();
      await page.waitForLoadState('networkidle');
      await page.waitForTimeout(800);
      const result = await page.evaluate(() => ({
        cls: (window as any).__t663Cls as number,
        shifts: (window as any).__t663Shifts,
        documentWidth: document.documentElement.scrollWidth,
        viewportWidth: innerWidth,
      }));
      expect(result.cls, `${pageSpec.name} CLS during mocked loading/data settling: ${JSON.stringify(result.shifts)}`).toBeLessThan(0.1);
      if (width === 390) {
        expect(result.documentWidth, `${pageSpec.name} phone width`).toBeLessThanOrEqual(result.viewportWidth + 1);
      }
    });
  }
}
