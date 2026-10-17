import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

// T-895 Market Insight redesign (owner, 17 Oct: "no wasted space and no lengthy text explanation, ui should be self
// explanatory"; spec: docs/reviews/2026-10/insight-audit-and-redesign-2026-10-17.md Part B). SIMULATED payloads only
// (tests/market-insight-fixtures.js), the clock fixed to 10:05 IST on a trading day, every backend request mocked here and
// anything unmocked fails closed (support/test.ts), so no live market data is read.
// Fails on the page before T-895: the question view hid 400-1,400 px behind an inner scroll, text blocks ran to 100+ words,
// seven font sizes, no freshness word per block, the OI chart showed ATM ±4 with no spot line, max pain or largest markers,
// and the OI panel stayed 300+ px of blank when OI was unavailable.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t895-insight-redesign
//   T895_SHOTS=<dir> (T895_TAG=before|after) also writes the screenshots for the lead.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

type Over = {oi?: {status: number; body: unknown}; session?: unknown};
async function mockInsight(page: Page, over: Over = {}) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-895 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/api/market-insight/context*', route => route.fulfill(json(F.CONTEXT_CONFIG)));
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(over.session ?? F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(over.oi ? json(over.oi.body, over.oi.status) : json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
  await page.route('**/api/market-insight/tracker/dashboard*', route => route.fulfill(json(F.TRACKER)));
  await page.route('**/api/market-insight/tracker/history*', route => route.fulfill(json(F.TRACKER_HISTORY)));
}

async function open(page: Page, width: number, height: number, over: Over = {}) {
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page, over);
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  await expect(page.locator('[data-card="spot"]')).toContainText('25,010.5', {timeout: 30_000});
}

test('T-895 the header strip is one row and every band card shows a number, one short line and its freshness (glyph + word)', async ({page}) => {
  await open(page, 1366, 768);
  const strip = await page.locator('[data-tour="strip"]').boundingBox();
  expect(strip!.height, 'strip one row').toBeLessThanOrEqual(40);
  const FRESH = /^[●⏸◷✕◌?◆]\s?(LIVE|STALE|CLOSED|DEMO|MODEL|UNAVAILABLE|LOADING|NOT LIVE|UNCHECKED|N\/A)\b/;
  const cards = page.locator('[data-card]');
  await expect(cards).toHaveCount(6);
  for (const card of await cards.all()) {
    const chip = card.locator('[data-fresh]');
    await expect(chip, `${await card.getAttribute('data-card')} freshness chip`).toHaveCount(1);
    expect((await chip.innerText()).trim()).toMatch(FRESH);
    // the band sub-line is never cut
    const cut = await card.evaluate(el => [...el.querySelectorAll('*')].some(e => (e as HTMLElement).scrollWidth > (e as HTMLElement).clientWidth + 1 && getComputedStyle(e).overflow !== 'visible'));
    expect(cut, `${await card.getAttribute('data-card')} has a cut line`).toBe(false);
  }
  await expect(page.locator('[data-card="pcr"] [data-fresh]')).toContainText('LIVE 30 s');
  // one 4-size type scale in the strip and the band; equal card heights
  const facts = await page.evaluate(() => {
    const sizes = new Set<number>();
    document.querySelectorAll('[data-tour="strip"] *, [data-tour="band"] *').forEach(el => {
      if ([...el.childNodes].some(c => c.nodeType === 3 && c.textContent!.trim()) && (el as HTMLElement).checkVisibility()) sizes.add(parseFloat(getComputedStyle(el).fontSize));
    });
    return {sizes: [...sizes], heights: [...new Set([...document.querySelectorAll('[data-card]')].map(c => Math.round(c.getBoundingClientRect().height)))]};
  });
  expect(facts.sizes.filter(x => ![12, 14, 16, 20].includes(x)), `font sizes ${facts.sizes}`).toEqual([]);
  expect(facts.heights, 'one card height').toHaveLength(1);
  // the explanation sits behind the card's i, one at a time
  await page.locator('[data-card="maxpain"] button[aria-label="Why: Max pain"]').click();
  await expect(page.locator('[data-card="maxpain"] [role="dialog"]')).toContainText('no evidence it attracts the index');
});

test('T-895 closed market: the chip names the payload stamp, not a constant close time', async ({page}) => {
  await open(page, 1366, 768, {session: F.CLOSED});
  await expect(page.locator('[data-card="pcr"] [data-fresh]')).toHaveText('◷ CLOSED · as of 10:04');   // the ATM payload's own stamp
  await expect(page.locator('[data-card="spot"] [data-fresh]')).toHaveText('◷ CLOSED · time n/a');      // the index payload carries no stamp
});


test('T-895 the OI ladder: ±10 strikes, ATM, the spot line between its strikes, max pain and the largest OI per side', async ({page}) => {
  await open(page, 1366, 768);
  const ladder = page.getByTestId('mi-ladder');
  await expect(ladder.locator('[data-strike]')).toHaveCount(21);
  await expect(ladder.locator('[data-atm]')).toHaveAttribute('data-strike', '25000');
  await expect(ladder.locator('[data-maxpain]')).toHaveAttribute('data-strike', '24950');
  await expect(ladder.locator('[data-largest="PE"]')).toHaveAttribute('data-strike', '24900');
  await expect(ladder.locator('[data-largest="CE"]')).toHaveAttribute('data-strike', '25200');
  await expect(ladder.locator('[data-runner-up="PE"]')).toHaveAttribute('data-strike', '24800');
  const pos = await ladder.evaluate(el => {
    const mid = (k: string) => { const b = el.querySelector(`[data-strike="${k}"]`)!.getBoundingClientRect(); return b.top + b.height / 2; };
    const line = el.querySelector('[data-spot-line]')!.getBoundingClientRect();
    return {line: line.top + line.height / 2, a: mid('25000'), b: mid('25050')};
  });
  // strikes run high to low: 25050 above 25000; spot 25010.5 sits 21 % of the way from 25000 towards 25050
  expect(pos.line).toBeLessThan(pos.a);
  expect(pos.line).toBeGreaterThan(pos.b);
  expect((pos.a - pos.line) / (pos.a - pos.b)).toBeCloseTo(0.21, 1);
  await expect(ladder.locator('[data-spot-line]')).toContainText('25,010.5');
  // values on hover / focus, in units and lots
  await expect(ladder.locator('[data-strike="24900"]')).toHaveAttribute('title', /24900 · CE 60.00 L \(80,000 lots\) · PE 95.00 L \(1,26,667 lots\)/);
  await expect(ladder.locator('[data-fresh]')).toHaveText('● LIVE 30 s');
  // the 21 rows use the column: every strike label readable, rows at least 16 px
  const heights = await ladder.locator('[data-strike]').evaluateAll(rows => rows.map(r => r.getBoundingClientRect().height));
  expect(Math.min(...heights)).toBeGreaterThanOrEqual(16);
});

test('T-895 OI unavailable: the ladder collapses to one line and the panel takes the width', async ({page}) => {
  await open(page, 1366, 768, {oi: {status: 503, body: {detail: 'T-895 fixture: OI unavailable'}}});
  const ladder = await page.getByTestId('mi-ladder').boundingBox();
  const row = await page.getByTestId('mi-content-row').boundingBox();
  const panel = await page.getByTestId('mi-panel').boundingBox();
  expect(ladder!.height, 'collapsed ladder').toBeLessThanOrEqual(48);
  expect(panel!.width / row!.width, 'panel spans the row').toBeGreaterThanOrEqual(0.95);
  await expect(page.getByTestId('mi-ladder')).toContainText('OI UNAVAILABLE');
  await expect(page.locator('[data-testid="mi-ladder"] [data-fresh]')).toContainText('UNAVAILABLE');
});

test('T-895 no layout shift across polls', async ({page}) => {
  await open(page, 1366, 768);
  await page.evaluate(() => {
    (window as unknown as {__cls: number}).__cls = 0;
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as {value: number; hadRecentInput: boolean}[]) if (!e.hadRecentInput) (window as unknown as {__cls: number}).__cls += e.value;
    }).observe({type: 'layout-shift', buffered: false});
  });
  await page.waitForTimeout(11_000);   // two 5 s polls of the band, ladder and question data
  expect(await page.evaluate(() => (window as unknown as {__cls: number}).__cls)).toBe(0);
});
