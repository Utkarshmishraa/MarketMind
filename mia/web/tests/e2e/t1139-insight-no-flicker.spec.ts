import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

// T-1139 (owner 20 Oct: "insight page has lot of flicker issues and index move is having the most flicker issues").
// SIMULATED payloads whose prices change on every poll, clock fixed to a trading session. A refresh must update values
// in place: no element of the Index move view may be torn down and rebuilt, and no card may change size, between polls.

let tick = 0;
let flaky = false;
let flakyOi = false;   // third test: the OI strike list comes back empty on alternate refreshes
let oiTick = 0;   // second test: every other refresh fails or comes back empty, as when Kite quotes are slow (T-1104)
const moved = (base: number) => Math.round((base + tick * 1.25) * 100) / 100;

async function mockInsight(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1139 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/api/market-insight/context*', route => route.fulfill(json(F.CONTEXT_CONFIG)));
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => {
    tick += 1;
    if (flaky && tick % 4 === 2) return route.fulfill(json({detail: 'quote timed out'}, 503));
    if (flaky && tick % 4 === 0) return route.fulfill(json({...F.INDICES, indices: []}));
    const body = JSON.parse(JSON.stringify(F.INDICES));
    for (const row of body.indices || []) {
      if (typeof row.last === 'number') { row.last = moved(row.last); row.change = moved(row.change ?? 0); }
    }
    return route.fulfill(json(body));
  });
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => {
    oiTick += 1;
    return route.fulfill(json(flakyOi && oiTick % 2 === 0 ? {...F.OI, strike_comparison: [], timeline: []} : F.OI));
  });
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
}

async function watchIndexMove(page: Page, tab: RegExp = /Index move/, card = 'indices') {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: new Date(F.NOW)});
  await page.clock.pauseAt(new Date(Number(new Date(F.NOW)) + 1000));
  await mockInsight(page);
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  await page.getByRole('tab', {name: tab}).click();
  const view = page.locator(`[data-mi-card="${card}"]`).first();
  await expect(view).toBeVisible();
  await expect.poll(() => tick).toBeGreaterThan(0);
  await page.clock.fastForward(5000);
  await expect.poll(() => tick).toBeGreaterThan(1);   // first completed poll; then watch
  const settled = () => expect.poll(() => page.evaluate(() =>
    (window as any).__TANSTACK_QUERY_CLIENT__.isFetching())).toBe(0);
  await settled();

  await page.evaluate(() => {
    const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
    const w = window as unknown as {__t1139: {removed: string[]; sizes: Record<string, string>; resized: string[]}};
    const size = () => Object.fromEntries([...root.querySelectorAll('[data-mi-card]')].map(c => [c.getAttribute('data-mi-card'), `${Math.round(c.getBoundingClientRect().height)}`]));
    w.__t1139 = {removed: [], sizes: size(), resized: []};
    new MutationObserver(list => {
      for (const m of list) m.removedNodes.forEach(n => {
        if (n.nodeType !== 1) return;
        const el = n as HTMLElement, card = (m.target as HTMLElement).closest?.('[data-mi-card]');
        w.__t1139.removed.push(`${el.tagName.toLowerCase()}.${String(el.className).split(/\s+/)[0]} in ${card?.getAttribute('data-mi-card') || 'page'}`);
      });
      const now = size();
      for (const [k, v] of Object.entries(now)) if (w.__t1139.sizes[k] && w.__t1139.sizes[k] !== v) w.__t1139.resized.push(`${k} ${w.__t1139.sizes[k]} -> ${v}`);
      w.__t1139.sizes = now;
    }).observe(root, {subtree: true, childList: true});
  });
  const start = tick;
  for (let refresh = 1; refresh <= 4; refresh++) {
    await page.clock.fastForward(5000);
    await expect.poll(() => tick).toBeGreaterThanOrEqual(start + refresh);
    await settled();
  }
  expect(tick).toBeGreaterThanOrEqual(start + 4);   // the same four completed refreshes
  const seen = await page.evaluate(() => (window as unknown as {__t1139: {removed: string[]; resized: string[]}}).__t1139);
  console.log('T-1139 removed:', JSON.stringify(seen.removed.slice(0, 40)), 'resized:', JSON.stringify(seen.resized.slice(0, 20)));
  return seen;
}

test('T-1139 Index move updates in place: nothing is rebuilt and no card changes size between polls', async ({page}) => {
  tick = 0; flaky = false;
  const seen = await watchIndexMove(page);
  expect(seen.removed, 'elements torn down and rebuilt by a refresh').toEqual([]);
  expect(seen.resized, 'cards that changed height on a refresh').toEqual([]);
});

test('T-1139 a failed or empty refresh keeps the last good values (no flash to UNAVAILABLE and back)', async ({page}) => {
  tick = 0; flaky = true;
  const seen = await watchIndexMove(page);
  expect(seen.removed, 'elements torn down by a failed / empty refresh').toEqual([]);
  expect(seen.resized, 'cards that changed height on a failed / empty refresh').toEqual([]);
  await expect(page.locator('[data-mi-card="indices"]')).toContainText('NIFTY BANK');
});

test('T-1139 OI concentration keeps its strikes when an OI refresh comes back empty', async ({page}) => {
  tick = 0; flaky = false; flakyOi = true; oiTick = 0;
  const seen = await watchIndexMove(page, /OI concentration/, 'doi');
  expect(seen.removed, 'elements torn down by an empty OI refresh').toEqual([]);
  expect(seen.resized, 'cards that changed height on an empty OI refresh').toEqual([]);
  flakyOi = false;
});
