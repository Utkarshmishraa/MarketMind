import {mkdir} from 'node:fs/promises';
import path from 'node:path';
import AxeBuilder from '@axe-core/playwright';
import {test, expect, type Page, type TestInfo} from './support/test';

const ATHENA_BASE = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:3000';
const AIAD_BASE = process.env.AIAD_WEB_BASE_URL || 'http://127.0.0.1:3101';
const VIEWPORTS = [[1280, 720], [1366, 768], [1536, 730], [1673, 908]] as const;
const ATHENA_ROUTES = [
  '/', '/dashboard', '/personal-trades', '/market-insight', '/chart', '/news', '/portfolio', '/session',
  '/settings', '/system', '/batches', '/development', '/insight', '/chat', '/audit',
  '/backtesting', '/ledger-maintenance', '/kite-callback', '/orchestrator',
] as const;
const AIAD_VIEWS = [
  ['Overview', 'overview', 'Overview', ''], ['Chat', 'chat', 'Chat', ''], ['History', 'history', 'History', ''],
  ['Knowledge', 'knowledge', 'Knowledge', ''], ['Market', 'market', 'Market', ''],
  ['Registry', 'registry', 'Registry', 'Applications'], ['Repository', 'repo', 'Repository', ''],
  ['Requests', 'requests', 'Requests', ''], ['Storage', 'storage', 'Storage', 'Storage and retention'],
  ['Admission', 'admission', 'Admission', 'Model admission'],
] as const;

test.use({baseURL: ATHENA_BASE, serviceWorkers: 'block'});

function json(body: unknown, status = 200) {
  return {status, contentType: 'application/json', body: JSON.stringify(body)};
}

function fixture(pathname: string): unknown {
  if (pathname.includes('/api/market-insight/oi/analytics/')) return {
    atm_strike: 22000,
    strike_comparison: [{strike: 22000, is_atm: true, ce_oi: 125000, pe_oi: 140000, ce_oi_chg: 1000, pe_oi_chg: 1500}],
  };
  if (pathname.endsWith('/api/aiad/status')) return {
    healthy: true, ollama: {status: 'ok', version: 'fixture', error: null}, models: [], warnings: [],
    hardware: {environment: 'SIMULATED', cpu: {model: 'fixture', physical_cores: 8, logical_cores: 16, utilization_percent: 3},
      ram: {used: 1, total: 8, available: 7}, gpus: [], inference_location: 'local', missing: []},
  };
  if (pathname.endsWith('/api/aiad/trust')) return {assessments: []};
  if (pathname.endsWith('/api/aiad/admission')) return {
    gpus: [], ram: {total: 8_000_000_000, available: 7_000_000_000}, cpu_percent: 3,
    reserves: {ram_bytes: 1_000_000, vram_bytes: 0, max_cpu_percent: 90, applied_ram_bytes: 1_000_000, source: 'fixture'},
    loaded: [], models: [], decisions: {}, note: 'SIMULATED fixture',
  };
  if (pathname.endsWith('/api/aiad/clients')) return {clients: [], capabilities: [], note: 'SIMULATED fixture'};
  if (pathname.endsWith('/api/aiad/models')) return {models: []};
  if (pathname.endsWith('/api/aiad/runs')) return {runs: [], categories: []};
  if (pathname.endsWith('/api/aiad/data/storage')) return {
    data_dir: 'SIMULATED', stores: [], filesystems: [], thresholds: {free_gb: 1, free_percent: 10},
    request_log_bytes_per_day: 0, warnings: [], retention: {value: 30, source: 'default', env_default: 30,
      changed_at: null, range: [1, 365]}, mia: {evidence_retention: 'SIMULATED', detail: 'fixture'},
  };
  if (pathname.endsWith('/api/aiad/data/requests')) return {
    items: [], facets: {clients: {}, statuses: {}, kinds: {}}, retention: {value: 30, source: 'default', env_default: 30},
  };
  if (pathname.endsWith('/api/aiad/data/knowledge/metrics')) return {documents: {count: 0, chunks: 0}};
  if (pathname.endsWith('/api/aiad/data/knowledge/search')) return {query: 'fixture', count: 0, results: []};
  if (pathname.endsWith('/api/aiad/market/status')) return {reachable: true, mia_url: 'SIMULATED', decision: null};
  if (pathname.endsWith('/api/aiad/market/analytics')) return {
    overall: {n_closed: 0, wins: 0, losses: 0, win_rate: null, win_rate_ci95: null, expectancy_points: null,
      avg_win_points: null, avg_loss_points: null, profit_factor: null, max_drawdown_points: null,
      longest_losing_streak: 0, total_points: null, avg_r: null, r_trades: 0,
      reliability: {label: 'insufficient', note: 'SIMULATED fixture'}},
    breakdowns: {}, excluded: {}, warnings: [], records_pulled: 0, records_unreadable: 0, note: 'SIMULATED fixture',
  };
  if (pathname.endsWith('/api/aiad/projects')) return {items: []};
  if (pathname.includes('/api/')) return {};
  return {ok: true, mode: 'SIMULATED'};
}

async function mockBackends(page: Page, base: string) {
  const origin = new URL(base).origin;
  const appOrigins = new Set([origin, new URL(AIAD_BASE).origin]);
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    // T-666: /chat redirects to the local AIAD web origin. Check the redirect, then
    // render a local fixture so this Athena route sweep never navigates to the live AIAD app.
    if (url.origin === origin && url.pathname === '/chat' && request.resourceType() === 'document') {
      const response = await route.fetch({maxRedirects: 0});
      const location = response.headers()['location'] || '';
      const target = new URL(location);
      expect(response.status(), 'Athena /chat should redirect').toBe(307);
      expect(target.origin, 'Athena /chat should target the local AIAD origin').toBe(new URL(AIAD_BASE).origin);
      expect(target.searchParams.get('tab'), 'Athena /chat should open AIAD Knowledge').toBe('knowledge');
      return route.fulfill({status: 200, contentType: 'text/html', body: '<!doctype html><html lang="en"><head><title>SIMULATED AIAD Knowledge</title></head><body><main><h1>Knowledge</h1><p>SIMULATED fixture</p></main></body></html>'});
    }
    // T-771: the Desk frame is the Orchestrator dashboard proxied at /orchestrator-ui on this origin (a backend page).
    if (url.origin === origin && url.pathname.startsWith('/orchestrator-ui')) {
      return route.fulfill({status: 200, contentType: 'text/html', body: '<!doctype html><html lang="en"><head><title>SIMULATED Desk</title></head><body><main><h1>Desk</h1><p>SIMULATED fixture</p></main></body></html>'});
    }
    const backend = !appOrigins.has(url.origin) || url.pathname.startsWith('/api/') || url.pathname.startsWith('/mia-backend/');
    if (!backend) return route.continue();
    // Charts keeps separate EventSource connections for idea updates and live
    // prices. Return valid empty streams instead of the generic JSON fixture.
    if (request.resourceType() === 'eventsource' && (
      url.pathname.endsWith('/api/orchestrator/events') || url.pathname.endsWith('/api/zerodha/prices/stream')
    )) {
      return route.fulfill({status: 200, contentType: 'text/event-stream', body: ': fixture connected\n\n'});
    }
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.fulfill(json({ok: true, mode: 'SIMULATED'}));
    return route.fulfill(json(fixture(url.pathname)));
  });
}

test('legacy dashboard and Insight URLs resolve to their single canonical pages', async ({page}) => {
  await mockBackends(page, ATHENA_BASE);

  await page.goto('/?dash=v2&shell=v2', {waitUntil: 'domcontentloaded'});
  await expect(page).toHaveURL(/\/dashboard\?dash=v2&shell=v2$/);
  await expect(page.getByRole('navigation', {name: 'Page tabs'}).getByRole('link', {name: 'Dashboard', exact: true})).toHaveAttribute('aria-current', 'page');

  await page.goto('/insight?mi=v2&index=NIFTY&q=q3&strike=25200CE', {waitUntil: 'domcontentloaded'});
  const target = new URL(page.url());
  expect(target.pathname).toBe('/market-insight');
  expect(Object.fromEntries(target.searchParams)).toEqual({mi: 'v2', index: 'NIFTY', q: 'q3', strike: '25200CE'});
  await expect(page.getByTestId('market-insight-screen')).toBeVisible();
});

async function inspect(page: Page, name: string, pathname: string, width: number, height: number, info: TestInfo, assertRoute?: () => Promise<void>, assertNoDocumentScroll = true) {
  const errors: string[] = [], failures: string[] = [], badResponses: string[] = [];
  page.on('pageerror', error => errors.push(`${error.name}: ${error.message.slice(0, 160)}`));
  page.on('console', message => { if (message.type() === 'error') errors.push(`console:${message.text().slice(0, 120)}`); });
  page.on('requestfailed', request => {
    // Next cancels speculative route prefetches when another navigation wins; those are not failed page dependencies.
    if (request.failure()?.errorText !== 'net::ERR_ABORTED') failures.push(`${request.method()} ${new URL(request.url()).pathname}`);
  });
  page.on('response', response => {
    if (response.status() >= 400) badResponses.push(`${response.status()} ${new URL(response.url()).pathname}`);
  });
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  const response = await page.goto(pathname, {waitUntil: 'domcontentloaded'});
  expect(response?.status(), `${name} document response`).toBeLessThan(400);
  await expect(page.locator('body')).toBeVisible();
  if (assertRoute) await assertRoute();
  await page.waitForLoadState('networkidle');
  const metrics = await page.evaluate(() => {
    const text = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const below = [] as {text: string; px: number; tag: string; className: string}[];
    for (let node = text.nextNode(); node; node = text.nextNode()) {
      if (!node.textContent?.trim()) continue;
      const parent = node.parentElement;
      if (!parent || parent.getClientRects().length === 0) continue;
      const style = getComputedStyle(parent);
      if (style.visibility === 'hidden' || style.display === 'none') continue;
      const px = Number.parseFloat(style.fontSize);
      if (px < 12) below.push({text: node.textContent.trim().slice(0, 36), px, tag: parent.tagName, className: String(parent.className)});
    }
    const escapingHidden: {element: string; scrollBox: string; offsetParent: string}[] = [];
    for (const el of [...document.querySelectorAll<HTMLElement>('*')]) {
      const style = getComputedStyle(el);
      const rect = el.getBoundingClientRect();
      if (style.position !== 'absolute' || rect.width === 0 || rect.height === 0) continue;
      const hidden = rect.width <= 1 || rect.height <= 1 || style.clip !== 'auto' || style.clipPath !== 'none' || style.visibility === 'hidden';
      if (!hidden) continue;
      let box = el.parentElement;
      while (box && !/(auto|scroll|hidden|clip)/.test(`${getComputedStyle(box).overflowX} ${getComputedStyle(box).overflowY}`)) box = box.parentElement;
      if (!box) continue;
      const offsetParent = el.offsetParent as HTMLElement | null;
      if (!offsetParent || !box.contains(offsetParent)) {
        escapingHidden.push({element: `${el.tagName}.${String(el.className).slice(0, 48)}`,
          scrollBox: `${box.tagName}.${String(box.className).slice(0, 48)}`,
          offsetParent: offsetParent ? `${offsetParent.tagName}.${String(offsetParent.className).slice(0, 48)}` : 'none'});
      }
    }
    return {width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight,
      viewportWidth: innerWidth, viewportHeight: innerHeight, below, escapingHidden,
      rawIsoTimestamps: `${document.body.innerText} ${[...document.querySelectorAll<HTMLElement>('[title]')]
        .filter(el => el.getClientRects().length > 0).map(el => el.title).join(' ')}`
        .match(/\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})\b/g) || []};
  });
  const dir = path.join(process.env.T617_SCREENSHOT_DIR || 'test-results/t617', `${name.replace(/[^a-z0-9]+/gi, '-')}-${width}x${height}`);
  await mkdir(path.dirname(dir), {recursive: true});
  await page.screenshot({path: `${dir}.png`, fullPage: true});
  expect(errors, `${name}: browser exceptions`).toEqual([]);
  expect(failures, `${name}: failed requests`).toEqual([]);
  expect(badResponses, `${name}: unsuccessful responses`).toEqual([]);
  expect(metrics.width, `${name}: horizontal overflow (${metrics.width}px > ${width + 1}px)`).toBeLessThanOrEqual(width + 1);
  if (assertNoDocumentScroll) {
    expect(metrics.height, `${name}: no page-level phantom scroll (${metrics.height}px > ${height + 1}px)`).toBeLessThanOrEqual(height + 1);
  }
  expect(metrics.escapingHidden, `${name}: hidden absolute elements escape their scroll box: ${JSON.stringify(metrics.escapingHidden)}`).toEqual([]);
  expect(metrics.rawIsoTimestamps, `${name}: visible raw ISO timestamps`).toEqual([]);
  expect(metrics.below, `${name}: visible text below 12px`).toEqual([]);
  if (width === 1366) {
    const accessibility = await new AxeBuilder({page}).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
    const serious = accessibility.violations.filter(issue => issue.impact === 'serious' || issue.impact === 'critical');
    expect(serious.map(issue => ({id: issue.id, impact: issue.impact, help: issue.help, nodes: issue.nodes.map(node => ({target: node.target, failure: node.failureSummary}))})),
      `${name}: axe-core serious/critical accessibility violations`).toEqual([]);
  }
  await info.attach(`${name.replace(/[^a-z0-9]+/gi, '-')}-${width}x${height}`, {
    body: await page.screenshot(), contentType: 'image/png',
  });
}

for (const route of ATHENA_ROUTES) {
  for (const [width, height] of VIEWPORTS) {
    test(`Athena route ${route} at ${width}x${height}`, async ({page}, info) => {
      await mockBackends(page, ATHENA_BASE);
      await inspect(page, route, route, width, height, info);
    });
  }
}

for (const [name, tab, selectedTab, heading] of AIAD_VIEWS) {
  for (const [width, height] of VIEWPORTS) {
    test(`AIAD ${name} at ${width}x${height}`, async ({page}, info) => {
      await mockBackends(page, AIAD_BASE);
      const pathname = `/?tab=${tab}`;
      await inspect(page, `AIAD-${name}`, `${AIAD_BASE}${pathname}`, width, height, info, async () => {
        await expect(page.getByRole('tab', {name: selectedTab, exact: true})).toHaveAttribute('aria-selected', 'true');
        if (heading) await expect(page.getByRole('heading', {name: heading, exact: true})).toBeVisible();
      }, false);
    });
  }
}

test('Market insight keeps the OI ladder legend at the 12 px floor on a phone', async ({page}) => {
  await mockBackends(page, ATHENA_BASE);
  await page.setViewportSize({width: 390, height: 844});
  const response = await page.goto('/market-insight', {waitUntil: 'domcontentloaded'});
  expect(response?.status(), 'Market insight document response').toBeLessThan(400);
  const legend = page.locator('[data-testid="mi-ladder"] [class*="ladderLegend"]');   // T-895: the ladder replaced the butterfly
  await expect(legend).toBeVisible();
  await expect.poll(() => legend.evaluate(el => Number.parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(12);
  const atm = page.locator('[data-strike="22000"] b');
  await expect(atm).toHaveText('▸22000◂');
  await expect.poll(() => atm.evaluate(el => Number.parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(12);
});

test('T-931 data-source history shows a readable IST timestamp', async ({page}) => {
  await mockBackends(page, ATHENA_BASE);
  await page.route('**/api/data-sources', route => route.fulfill(json({
    providers: [
      {name: 'KITE', supports: ['indices'], configured: true, healthy: true},
      {name: 'INSIGHT_REMOTE', supports: ['indices'], configured: true, healthy: true},
    ],
    selection: {indices: 'KITE'},
    data_types: {indices: 'Index quotes'},
    default: {indices: 'KITE'},
    history: [{at: '2026-10-07T05:10:00+00:00', data_type: 'indices', from: 'KITE', to: 'INSIGHT_REMOTE'}],
  })));
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T10:00:00+05:30'));
  await page.goto('/settings?settings=v1', {waitUntil: 'domcontentloaded'});
  await page.getByRole('button', {name: 'Market data sources'}).click();
  await page.getByText('Recent changes (1)', {exact: true}).click();
  await expect(page.getByText('7 Oct 2026, 10:40 IST · indices: Kite → Remote Insight', {exact: true})).toBeVisible();
  await expect(page.getByText('2026-10-07T05:10:00+00:00', {exact: true})).toHaveCount(0);
});
