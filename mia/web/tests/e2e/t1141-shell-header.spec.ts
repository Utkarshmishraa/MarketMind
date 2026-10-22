import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {installProbe, readProbe} from './support/stability';

// T-1141 (owner 20 Oct): "Tabs should come to left ... with MarketMind as name of product along with other tabs ... and rest
// (holiday, time, kite, ws, sound, alerts - direct navigation to incoming alerts from any page) stays on the right side of
// top bar. Rest everything on bottom of the screen in footer", "a generic appshell so nothing flickers", and no page
// repeats the session, Kite, Insight or clock chips. SIMULATED backends, fixed clock. On the old shell this fails: the
// header had no Kite / WS / alerts and the footer carried the phase and Kite pills.

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const NOW = new Date('2026-10-19T10:00:00+05:30');

async function mockShell(page: Page, {kiteExpired = false, streamDelay = 0, stream = {state: 'connected', connected: true, connections: 1, subscribed: 212, ticking: true, lastTickAgeS: 1, engine: 'SIMULATED'} as unknown} = {}) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    const p = url.pathname;
    if (p.endsWith('/api/operations/board')) return route.fulfill(json({schema: 'mm.operations_board.v1',
      header: {overall: 'OK', incidents_today: {count: 0}}, computed_at: NOW.toISOString()}));
    if (p.endsWith('/api/shell/stream')) { if (streamDelay) await new Promise(r => setTimeout(r, streamDelay)); return route.fulfill(json(stream)); }
    if (p.endsWith('/api/orchestrator/session/mode')) return route.fulfill(json({mode: 'LIVE', session: 'ACTIVE', trading_day: true}));
    if (p.endsWith('/broker/kite/status')) return route.fulfill(json(kiteExpired ? {connected: false, hasCredentials: true, tokenExpired: true, tokenUnverified: false}
      : {connected: true, hasCredentials: true, tokenExpired: false, tokenUnverified: false, connectedSince: '2026-10-19T01:35:00Z'}));
    if (p.endsWith('/session/today')) return route.fulfill(json({checks: [{name: 'Services', status: 'PASS'}, {name: 'Kite', status: 'PASS'}]}));
    if (p.endsWith('/api/market/indices')) return route.fulfill(json({status: 'OK', indices: [{timestamp: '2026-10-19T04:29:58Z'}]}));
    if (p.endsWith('/api/data-sources')) return route.fulfill(json({selection: {indices: 'KITE', option_chain: 'KITE'}}));
    if (p.endsWith('/api/orchestrator/settings-overview')) return route.fulfill(json({settings: [{id: 'rules.trading_mode', value: 'SHADOW'}]}));
    if (p.endsWith('/api/shell/context')) return route.fulfill(json({readOnly: true, machine: {role: 'live'}, staleSeconds: 120}));
    return route.fulfill(json({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

const header = (page: Page) => page.locator('[data-shell="app"] > header');
const footer = (page: Page) => page.locator('[data-shell="app"] > footer');

test('T-1141 one top bar: MarketMind and the tabs on the left; session, Kite, WS, sound, alerts and the clock on the right', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await mockShell(page);
  for (const width of [1280, 1366, 1673, 1920]) {
    await page.setViewportSize({width, height: 800});
    await page.goto('/dashboard');
    const status = page.getByTestId('shell-header-status');
    await expect(status.locator('[data-chip="ws"]')).toHaveAttribute('data-tone', 'ok');
    await expect(status.locator('[data-chip="kite"]')).toContainText('Kite connected');
    await expect(header(page).getByTestId('shell-brand')).toHaveText('MarketMind');
    for (const chip of ['phase', 'kite', 'ws', 'alerts', 'clock']) {
      await expect(header(page).locator(`[data-chip="${chip}"]`), `${chip} at ${width}`).toHaveCount(1);
      await expect(footer(page).locator(`[data-chip="${chip}"]`), `${chip} not in the footer at ${width}`).toHaveCount(0);
      await expect(header(page).locator(`[data-chip="${chip}"]`), `${chip} fully visible at ${width}`).toBeInViewport({ratio: 1});
    }
    await expect(header(page).locator('[data-control="sound"]')).toHaveCount(1);
    await expect(footer(page).locator('[data-control="sound"]')).toHaveCount(0);
    // server-owned platform health; the pill stacks its possible words for a stable width, so read its label
    await expect(footer(page).locator('[data-chip="system"]')).toHaveAttribute('aria-label', /^System OK\b/);
    // left: brand then tabs; right: the status group; one row, nothing clipped or pushed sideways
    const geo = await page.evaluate(() => {
      const box = (q: string) => document.querySelector(q)!.getBoundingClientRect();
      const row = document.querySelector('[data-shell="app"] > header > div')!;
      return {brand: box('[data-testid="shell-brand"]'), nav: box('nav[aria-label="Page tabs"]'), status: box('[data-testid="shell-header-status"]'),
        header: box('[data-shell="app"] > header'), overflow: row.scrollWidth > row.clientWidth + 1,
        tabsClipped: (() => { const n = document.querySelector('nav[aria-label="Page tabs"]')!; return n.scrollWidth > n.clientWidth + 1; })(), page: document.documentElement.scrollWidth > innerWidth};
    });
    expect(geo.brand.right, `brand left of the tabs at ${width}`).toBeLessThanOrEqual(geo.nav.left + 1);
    expect(geo.nav.right, `tabs end before the status at ${width}`).toBeLessThanOrEqual(geo.status.left + 1);
    expect(geo.overflow || geo.page, `no overflow at ${width}`).toBe(false);
    expect(geo.tabsClipped, `all nine tabs fit beside the status at ${width}`).toBe(false);
    expect(Math.round(geo.header.height), `one-row header at ${width} (T-1170: one 36 px bar from 1280 px that fits its items)`).toBe(36);
  }
});

test('T-1141 a Kite warning keeps its words in the top bar and the tabs still fit (1280 and 1366)', async ({page}) => {
  await page.clock.setFixedTime(new Date('2026-10-19T07:30:00+05:30'));
  await mockShell(page, {kiteExpired: true});
  for (const width of [1280, 1366]) {
    await page.setViewportSize({width, height: 800});
    await page.goto('/dashboard');
    const kite = page.getByTestId('shell-header-status').locator('[data-chip="kite"]');
    await expect(kite).toHaveAttribute('data-tone', 'critical');
    await expect(kite).toContainText('Kite: log in');
    await expect(kite).toBeInViewport({ratio: 1});
    const clipped = await page.evaluate(() => { const n = document.querySelector('nav[aria-label="Page tabs"]')!; const r = document.querySelector('[data-shell="app"] > header > div')!;
      return n.scrollWidth > n.clientWidth + 1 || r.scrollWidth > r.clientWidth + 1; });
    expect(clipped, `tabs and status fit at ${width}`).toBe(false);
  }
});

test('T-1141 the top bar keeps its size while its data arrives (late Kite stream): no layout shift', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockShell(page, {streamDelay: 1500});
  await page.goto('/dashboard');
  await expect(page.getByTestId('shell-header-status')).toBeVisible();
  await installProbe(page, '[data-shell="app"] > header, [data-shell="app"] > footer, nav[aria-label="Page tabs"]');
  await expect(page.getByTestId('shell-header-status').locator('[data-chip="ws"]')).toHaveAttribute('data-tone', 'ok', {timeout: 10_000});
  const seen = await readProbe(page);
  expect(seen.jumps, 'header, footer and tabs keep their height').toEqual({});
  expect(seen.cls, 'layout shift while the status loads').toBeLessThan(0.01);
});

test('T-1141 the Kite stream state reads plainly; an unreadable engine is never shown as connected', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockShell(page, {stream: {state: 'unreadable', reason: 'SIMULATED engine timeout'}});
  await page.goto('/dashboard');
  const ws = page.getByTestId('shell-header-status').locator('[data-chip="ws"]');
  await expect(ws).toHaveAttribute('data-tone', 'action');
  await expect(ws).toHaveAttribute('title', 'Kite stream unreadable: SIMULATED engine timeout');
});

test('T-1141 Alerts opens the Desk from any page', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockShell(page);
  await page.goto('/ai/news');
  await page.getByTestId('shell-header-status').locator('[data-chip="alerts"]').click();
  await expect(page).toHaveURL(/\/orchestrator\?focus=latest$/);   // T-1261: Alerts opens the Desk on the newest alert
});

test('T-1141 pages repeat none of the top bar: no second session, Kite, READ-ONLY or Kite stream chip', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockShell(page);
  for (const path of ['/dashboard', '/market-insight', '/chart', '/personal-trades', '/ai/news', '/system']) {
    await page.goto(path);
    await expect(page.getByTestId('shell-header-status').locator('[data-chip="kite"]')).toBeVisible();
    const content = page.locator('#shell-content');
    await expect(content, `${path}: no repeated status`).not.toContainText(/KITE ACTIVE|Kite indices|Kite stream ·|READ-ONLY|SESSION UNKNOWN/);
    await expect(page.locator('[data-chip="kite"]'), `${path}: one Kite chip`).toHaveCount(1);
  }
});

test('T-1141 phone: the top bar fits with the page menu; status stays readable', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.clock.setFixedTime(NOW);
  await mockShell(page);
  await page.goto('/dashboard');
  await expect(page.getByRole('button', {name: 'Open page menu'})).toBeVisible();
  for (const chip of ['phase', 'kite', 'ws', 'alerts', 'clock']) await expect(header(page).locator(`[data-chip="${chip}"]`), chip).toBeInViewport({ratio: 1});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
