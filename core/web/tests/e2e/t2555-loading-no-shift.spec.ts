import {test, expect, type Page} from './support/test';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';
import {mockInsightContext} from './support/config-context';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {mockBackends as mockChartBackends} from './support/chart-fixtures';
import {SHELL_NOW} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';

// T-2555 / T-2561 / T-2563 / T-2565 (owner 31 Oct; reverted 1 Nov when the card set or heights moved as data landed):
// while a page's first reads are pending it shows its FIXED card list, each card titled with a loading body in a box of
// its final height, so nothing moves when the data lands. Measured here on the first open of each page with slow
// SIMULATED reads, at the laptop size and the owner's phone width (384 x 723): the page's own layout shift stays about 0,
// and the titled cards are on screen before the slowest read answers. Fixed clock.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));
const slow = (body: unknown, ms: number) => async (r: {fulfill: (o: unknown) => Promise<void>}) => { await sleep(ms); await r.fulfill(json(body)); };

/** Counts this page's own layout shift (the shell's index prices excluded) and logs each shift's moved cards. */
async function watchShift(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as {__cls: number; __shifts: string[]; __ctx: number};
    w.__cls = 0; w.__shifts = []; w.__ctx = 0;
    new PerformanceObserver(list => { for (const e of list.getEntries() as unknown as {value: number; hadRecentInput: boolean; sources?: {node?: Node}[]}[]) {
      const els = (e.sources || []).map(x => { const n = x.node; return n && n.nodeType === 3 ? n.parentElement : (n as Element | undefined); });
      const own = els.some(el => Boolean(el?.closest('[data-ui-page]')));
      if (e.hadRecentInput || !own) continue;
      w.__cls += e.value;
      if (els.some(el => Boolean(el?.closest('[data-side="context"]')))) w.__ctx += e.value;   // Charts' context column
      const rects = (e.sources || []).map((x: {previousRect?: DOMRectReadOnly; currentRect?: DOMRectReadOnly}) => `x${Math.round(x.previousRect?.x ?? -1)}>${Math.round(x.currentRect?.x ?? -1)}w${Math.round(x.previousRect?.width ?? -1)}>${Math.round(x.currentRect?.width ?? -1)} ${Math.round(x.previousRect?.y ?? -1)}>${Math.round(x.currentRect?.y ?? -1)}h${Math.round(x.previousRect?.height ?? -1)}>${Math.round(x.currentRect?.height ?? -1)}`);
      w.__shifts.push(`${e.value.toFixed(4)}@${Math.round(performance.now())} ${els.map(el => `${el?.closest('[data-card]')?.getAttribute('data-card') || ''}:${el?.tagName}.${String(el?.className || '').slice(0, 24)}[${(el?.textContent || '').slice(0, 20)}]`).join(',')} ${rects.join(',')} cards=${document.querySelectorAll('[data-card]').length}`);
    } }).observe({type: 'layout-shift', buffered: true});
  });
}
const shift = (page: Page) => page.evaluate(() => { const w = window as unknown as {__cls: number; __shifts: string[]; __ctx: number}; return {__cls: w.__cls, __shifts: w.__shifts, __ctx: w.__ctx}; });

async function mockSlowOptions(page: Page) {
  await mockShell(page, {});
  await mockInsightContext(page, F.CONTEXT_CONFIG, {handle: (route, body) => slow(body, 300)(route)});
  await page.route('**/api/market-data/market/session*', slow(F.OPEN, 300));
  await page.route('**/api/market-data/oi/analytics/*', slow(F.OI, 1500));
  await page.route('**/api/market-data/signals/atm-signals*', slow(F.ATM, 2500));
  await page.route('**/api/market-data/signals/smart-money/*', slow(F.SMART_MONEY, 1200));
  await page.route('**/api/market-data/market/option-chain/*', slow(F.CHAIN, 1200));
  await page.route('**/api/market-data/signals/decision/*', slow(F.DECISION, 800));
}

/** The top and height of the page's parts above and in the grid (to name what moved). */
const parts = (page: Page) => page.evaluate(() => ['.ui-kpis', '.ui-grid', ...[...document.querySelectorAll('[data-card]')].map(e => `[data-card="${e.getAttribute('data-card')}"]`)]
  .map(sel => { const el = document.querySelector(sel); if (!el) return `${sel}:none`; const r = el.getBoundingClientRect(); return `${sel.replace(/\[data-card="|"\]/g, '')}:${Math.round(r.top)}/${Math.round(r.height)}`; }).join(' '));

const SIZES = [{w: 1366, h: 768}, {w: 384, h: 723}];
test.setTimeout(120_000);

for (const size of SIZES) {
  test(`Options at ${size.w} px: titled cards while the first reads are pending, no shift when they land`, async ({page}) => {
    await watchShift(page);
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockSlowOptions(page);
    await page.setViewportSize({width: size.w, height: size.h});
    await page.goto('/market-insight?symbol=NIFTY');
    await expect(page.locator('[data-card="ladder"] [role="status"]').first()).toBeVisible({timeout: 40_000});
    const pendingCards = await page.locator('[data-card]').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
    const pendingParts = await parts(page);
    await expect(page.locator('[data-card="ladder"] [data-strike]').first()).toBeVisible({timeout: 15_000});
    await expect(page.locator('[data-card="signals"] [data-testid="near-price"]')).toBeVisible({timeout: 15_000});
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(1500);
    const s = await shift(page);
    const finalCards = await page.locator('[data-card]').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
    expect(s.__cls, `layout shift across the first open; pending ${pendingCards.join(',')}; final ${finalCards.join(',')}; shifts ${JSON.stringify(s.__shifts)}; parts ${pendingParts} -> ${await parts(page)}`).toBeLessThanOrEqual(0.005);
  });
}

/** The Dashboard's reads that decide its cards, answered late (each through the fixture's own answer). */
async function mockSlowDashboard(page: Page) {
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  const late = (ms: number) => async (route: {fallback: () => Promise<void>}) => { await sleep(ms); await route.fallback(); };
  await page.route('**/api/ideas/api/ideas/monitor*', late(1200));
  await page.route('**/api/ideas/api/ideas/premarket-plan*', late(1800));
  await page.route('**/api/broker/broker/kite/dashboard/**', late(1500));
  await page.route('**/api/ideas/api/market/indices*', late(700));
}

for (const size of SIZES) {
  test(`Dashboard at ${size.w} px: Ideas on the Desk and the NIFTY plan are in place from the start, no shift when the reads land`, async ({page}) => {
    await watchShift(page);
    await page.clock.setFixedTime(new Date(AT));
    await mockSlowDashboard(page);
    await page.setViewportSize({width: size.w, height: size.h});
    await page.goto('/dashboard');
    await expect(page.locator('[data-card="niftyplan"] [role="status"]').first()).toBeVisible({timeout: 40_000});
    const pendingCards = await page.locator('[data-card]').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
    expect(pendingCards.slice(0, 2)).toEqual(['desk', 'niftyplan']);
    const pendingParts = await parts(page);
    await expect(page.locator('[data-card="niftyplan"] [data-testid^="nifty-plan"]').first()).toBeVisible({timeout: 15_000});
    await expect(page.locator('[data-card="heat"]')).toBeVisible({timeout: 15_000});
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(1500);
    const s = await shift(page);
    const finalCards = await page.locator('[data-card]').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
    expect(s.__cls, `layout shift across the first open; pending ${pendingCards.join(',')}; final ${finalCards.join(',')}; shifts ${JSON.stringify(s.__shifts)}; parts ${pendingParts} -> ${await parts(page)}`).toBeLessThanOrEqual(0.005);
  });
}

// T-2563: Charts' context cards during the chart's first candle read: from 1181 px the cards are laid out hidden (T-1648)
// and their titles with loading lines show over that reserved column; on a phone the cards fold under the chart.
for (const size of SIZES) {
  test(`Charts at ${size.w} px: the context cards show titled loading boxes during the first candle read, no shift when it lands`, async ({page}) => {
    await watchShift(page);
    await page.clock.setFixedTime(new Date(AT));
    await mockChartBackends(page);
    const late = (ms: number) => async (route: {fallback: () => Promise<void>}) => { await sleep(ms); await route.fallback(); };
    await page.route('**/api/broker/zerodha/candles/history*', late(1500));
    await page.route('**/api/ideas/api/ideas/ideas*', late(1200));
    await page.setViewportSize({width: size.w, height: size.h});
    await page.goto('/chart');
    if (size.w >= 1181) {
      await expect(page.getByTestId('live-chart-context-loading')).toBeVisible({timeout: 40_000});
      await expect(page.getByTestId('live-chart-context-loading')).toContainText('Trade levels');
    }
    await expect(page.getByTestId('live-chart-frame').getByRole('heading', {level: 2, name: /NIFTY 13th w OCT 25200 CE/})).toBeVisible({timeout: 40_000});
    const pendingParts = await parts(page);
    await expect(page.getByTestId('live-chart-context-loading')).toHaveCount(0, {timeout: 15_000});
    await expect(page.getByTestId('live-chart-session-facts').locator('dl')).toHaveCount(1, {timeout: 15_000});
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(1500);
    const s = await shift(page);
    // the context cards never move. The page's other shifts are not this change's: the KPI strip re-lays out when the
    // chart's subject is decided (a tile is added; 0.22 on a phone, 0.01-0.03 at 1366, the same before this change: a
    // separate ticket) and the chart's second pane draws itself; t1394-charts keeps its 0.02 page budget.
    const msg = `shifts ${JSON.stringify(s.__shifts)}; parts ${pendingParts} -> ${await parts(page)}`;
    expect(s.__ctx, `context-card shift; ${msg}`).toBe(0);
  });
}

// T-2565: News draws one titled loading card while the feed's first read is pending; the answer's section cards replace
// it (a fixed set of section cards would move: the answer decides which sections exist and how wide each is).
for (const size of SIZES) {
  test(`News at ${size.w} px: a titled loading card while the feed is read, no shift when the sections land`, async ({page}) => {
    await watchShift(page);
    const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
    const story = (id: string, msAgo: number, tickers: string[]) => ({id, title: `India story ${id} (fixture)`, url: `https://publisher.test/${id}`,
      source: 'Google News RSS | The Economic Times', publishedAt: iso(msAgo), region: 'IN', tickers, verification: {sourceCount: 2},
      indiaImpact: [{channel: 'Rates / currency / capital flows', interpretation: 'fixture'}]});
    const feed = {items: [story('a', 20 * 60_000, ['RELIANCE', 'HDFCBANK']), story('b', 26 * 3600_000, []), story('c', 40 * 60_000, ['INFY'])],
      total: 3, page: {hasMore: false, nextOffset: null}, ingestion: {sourceCount: 4, activeSources: 7, sourcesCompleted: 7, refreshing: false}, fetchedAt: iso(60_000)};
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.route('**/api/operations/board', route => route.fulfill(json(BOARD_AI_ON)));
    await page.route(u => /\/api\/broker\/news$/.test(u.pathname), async route => { await sleep(1500); await route.fulfill(json(feed)); });
    await page.setViewportSize({width: size.w, height: size.h});
    await page.goto('/news');
    await expect(page.locator('[data-card="loading"]')).toContainText('Market news', {timeout: 40_000});
    await expect(page.locator('[data-card="loading"] [role="status"]').first()).toBeVisible();
    await expect(page.locator('[data-card="loading"]')).toHaveCount(0, {timeout: 15_000});
    await expect(page.locator('[data-card]').first()).toBeVisible();
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(1500);
    const s = await shift(page);
    expect(s.__cls, `layout shift across the first open; shifts ${JSON.stringify(s.__shifts)}; parts ${await parts(page)}`).toBeLessThanOrEqual(0.005);
  });
}
