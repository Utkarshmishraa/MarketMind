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

type Over = {oi?: {status: number; body: unknown}; session?: unknown; indices?: unknown};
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
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(over.indices ?? F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(over.oi ? json(over.oi.body, over.oi.status) : json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
}

async function open(page: Page, width: number, height: number, over: Over = {}) {
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page, over);
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  await expect(page.locator('[data-card="spot"]')).toContainText('25,010.5', {timeout: 30_000});
}

test('T-1086 Insight Spot uses the last-session close and move until the open', async ({page}) => {
  const indices = {...F.INDICES, indices: F.INDICES.indices.map(row => ({...row,
    last: 0, change: 0, percent_change: 0,
    last_session: {date: '2026-10-21', close: 22811.35, change: -77.6, change_pct: -0.34,
      previous_date: '2026-10-20', previous_close: 22888.95, source: 'KITE_DAILY_CANDLES'},
  }))};
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-22T06:30:00+05:30'));
  await mockInsight(page, {session: {session_state: 'CLOSED', is_market_open: false, current_time_ist: '06:30:00', current_date_ist: '2026-10-22'}, indices});
  await page.goto('/market-insight');
  const spot = page.locator('[data-card="spot"]');
  await expect(spot).toContainText('22,811.35');
  await expect(spot).toContainText('last session · 2026-10-21');
  await expect(spot).toContainText('-77.60');
  await expect(spot).toContainText('-0.34%');
});

test('T-1086 Insight uses the saved last-session ΔOI before the first tick', async ({page}) => {
  const zeroToday = {...F.OI, strike_comparison: F.OI.strike_comparison.map(row => ({...row, ce_oi_chg: 0, pe_oi_chg: 0}))};
  const lastSession = {...zeroToday, atm_strike: 25000, strike_comparison: F.OI.strike_comparison.map((row, i) => ({...row,
    ce_oi_chg: i % 2 ? -15000 : 20000, pe_oi_chg: i % 2 ? 32000 : -9000}))};
  const oi = {...zeroToday, last_session: {date: '2026-10-16', atm_strike: 25000, strike_comparison: lastSession.strike_comparison}};
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-19T06:30:00+05:30'));
  await mockInsight(page, {session: {session_state: 'CLOSED', is_market_open: false, current_time_ist: '06:30:00', current_date_ist: '2026-10-19'},
    oi: {status: 200, body: oi}});
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  const chart = page.locator('[data-viz="doi-bars"]');
  await expect(chart).toContainText('last session · 16 Oct');
  await expect(chart.locator('[data-bar]')).not.toHaveCount(0);
  await expect(chart.locator('[data-bar]')).toHaveCount(42);
});

const TABS = ['q1', 'q2', 'q3', 'q5', 'ref'];
async function ask(page: Page, q: string) {
  await page.locator(`[aria-label="Questions"] [data-q="${q}"]`).click();
  await expect(page.locator('#mi-question-view')).toHaveAttribute('data-question', q);
  if (q === 'q3') await expect(page.locator('[data-viz="liquidity"]')).toBeVisible();
  await page.waitForTimeout(250);
}

/**
 * What a reader sees, measured in the page: the question view's hidden overflow, sideways scroll, the longest visible text
 * block (words in one block-level box of inline content), the font sizes of visible text, and the blank share of the main
 * content row (8 px cells farther than 8 px from any text line, control or drawing, inside the viewport).
 */
async function measure(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
    const view = document.querySelector('#mi-question-view') as HTMLElement | null;
    const visible = (el: Element) => (el as HTMLElement).checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true}) ?? true;
    const words = (s: string) => s.split(/\s+/).filter(w => /[\p{L}\p{N}]/u.test(w)).length;
    let longest = {words: 0, text: ''};
    const sizes = new Set<number>();
    const offScale: string[] = [];
    root.querySelectorAll('*').forEach(node => {
      const el = node as HTMLElement;
      if (!visible(el) || el.closest('[role="dialog"]')) return;
      const box = el.getBoundingClientRect();
      if (box.width <= 1 || box.height <= 1) return;   // screen-reader-only text
      const own = [...el.childNodes].some(c => c.nodeType === 3 && c.textContent!.trim());
      if (own) {
        const size = Math.round(parseFloat(getComputedStyle(el).fontSize) * 10) / 10;
        sizes.add(size);
        if (![12, 14, 16, 20].includes(size) && offScale.length < 4) offScale.push(`${size}px ${el.tagName.toLowerCase()}.${String(el.className).slice(0, 40)} "${(el.textContent || '').trim().slice(0, 30)}"`);
      }
      const display = getComputedStyle(el).display;
      if (display.startsWith('inline') || display === 'contents' || display === 'none') return;
      const blockKids = [...el.querySelectorAll('*')].some(k => { const d = getComputedStyle(k).display; return !d.startsWith('inline') && d !== 'none' && d !== 'contents'; });
      if (blockKids) return;
      const t = (el.innerText || '').trim();
      const n = words(t);
      if (n > longest.words) longest = {words: n, text: t.slice(0, 160)};
    });
    const row = document.querySelector('[data-testid="mi-content-row"]') as HTMLElement | null;
    let blank = null as null | number;
    if (row) {
      const r = row.getBoundingClientRect(), step = 8, pad = 8;
      const top = Math.max(r.top, 0), bottom = Math.min(r.bottom, innerHeight), left = Math.max(r.left, 0), right = Math.min(r.right, innerWidth);
      const cols = Math.ceil((right - left) / step), rows = Math.ceil((bottom - top) / step);
      const grid = Array.from({length: rows}, () => new Uint8Array(cols));
      const clip = view ? view.getBoundingClientRect() : null;
      const mark = (b: DOMRect, inView: boolean, p = pad) => {
        if (b.width < 1 || b.height < 1) return;
        let t = b.top - p, btm = b.bottom + p;
        if (inView && clip) { t = Math.max(t, clip.top); btm = Math.min(btm, clip.bottom); }
        const x0 = Math.max(0, Math.floor((b.left - p - left) / step)), x1 = Math.min(cols - 1, Math.floor((b.right + p - left) / step));
        const y0 = Math.max(0, Math.floor((t - top) / step)), y1 = Math.min(rows - 1, Math.floor((btm - top) / step));
        for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) grid[y][x] = 1;
      };
      const walker = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        if (!n.textContent?.trim() || !visible(n.parentElement!)) continue;
        const range = document.createRange(); range.selectNodeContents(n);
        const inView = Boolean(view && view.contains(n));
        for (const b of range.getClientRects()) mark(b, inView);
      }
      row.querySelectorAll('button, summary, select, input, svg, table, [role="img"], [data-viz], [data-bar]').forEach(el => {
        if (visible(el)) mark(el.getBoundingClientRect(), Boolean(view && view.contains(el)), 0);
      });
      let empty = 0;
      for (const line of grid) for (const c of line) if (!c) empty += 1;
      blank = cols * rows ? empty / (cols * rows) : null;
    }
    // labels and values are never cut: no element with its own text overflows a box that hides it (ellipsis or clip)
    const clipped: string[] = [];
    root.querySelectorAll('*').forEach(node => {
      const el = node as HTMLElement;
      if (!visible(el) || el.closest('[role="dialog"], [data-drawer]')) return;
      if (![...el.childNodes].some(c => c.nodeType === 3 && c.textContent!.trim())) return;
      const r = el.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1) return;   // screen-reader-only text
      const cs = getComputedStyle(el);
      if (cs.overflowX === 'visible' && cs.textOverflow !== 'ellipsis') return;
      if (el.scrollWidth > el.clientWidth + 1 && clipped.length < 6) clipped.push(`${el.tagName.toLowerCase()} "${(el.textContent || '').trim().slice(0, 40)}"`);
    });
    // no card hides part of its content (cut by the card or behind an inner scroll)
    const overfull = [...root.querySelectorAll('[data-mi-card], [data-card], [data-testid="mi-ladder"]')]
      .filter(c => (c as HTMLElement).scrollHeight > (c as HTMLElement).clientHeight + 1)
      .map(c => `${c.getAttribute('data-mi-card') || c.getAttribute('data-card') || 'ladder'} ${(c as HTMLElement).scrollHeight}>${(c as HTMLElement).clientHeight}`);
    return {
      clipped, overfull,
      hidden: view ? view.scrollHeight - view.clientHeight : null,
      sideways: document.documentElement.scrollWidth > innerWidth + 1,
      pageTall: document.documentElement.scrollHeight > innerHeight + 1,
      longest, sizes: [...sizes].sort((a, b) => a - b), offScale, blank,
    };
  });
}

const log = (label: string, value: unknown) => console.log(`T895 ${label} ${JSON.stringify(value)}`);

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

// T-1145 RECURRING (owner 20 Oct): the collapse re-flowed the whole page each time an index without OI was picked; the ladder
// now keeps its column and says why it is empty inside it (replaces the T-895 one-line collapse)
test('T-895/T-1145 OI unavailable: the ladder keeps its column and shows the reason; the panel keeps its width', async ({page}) => {
  await open(page, 1366, 768, {oi: {status: 503, body: {detail: 'T-895 fixture: OI unavailable'}}});
  const ladder = await page.getByTestId('mi-ladder').boundingBox();
  const row = await page.getByTestId('mi-content-row').boundingBox();
  const panel = await page.getByTestId('mi-panel').boundingBox();
  expect(ladder!.height / row!.height, 'the ladder keeps its full column').toBeGreaterThanOrEqual(0.9);
  expect(panel!.width / row!.width, 'the panel keeps its share (about 70 %)').toBeLessThanOrEqual(0.75);
  await expect(page.getByTestId('mi-ladder')).toHaveAttribute('data-empty', 'unavailable');
  await expect(page.getByTestId('mi-ladder')).toContainText('OI UNAVAILABLE');
  await expect(page.locator('[data-testid="mi-ladder"] [data-fresh]')).toContainText('UNAVAILABLE');
});

for (const [width, height] of [[1366, 768], [1673, 908], [1920, 1080]] as const) {
  test(`T-895 every answer on one screen at ${width}x${height}: no inner scroll, short text, four font sizes, little blank`, async ({page}) => {
    await open(page, width, height);
    const results: Record<string, Awaited<ReturnType<typeof measure>>> = {};
    for (const q of TABS) {
      const tab = page.locator(`[aria-label="Questions"] [data-q="${q}"]`);
      if (!(await tab.count())) { results[q] = null as never; continue; }
      await ask(page, q);
      results[q] = await measure(page);
      if (process.env.T895_SHOTS && width !== 1920) {
        await page.screenshot({path: `${process.env.T895_SHOTS}/${process.env.T895_TAG || 'after'}-${width}x${height}-${q}.png`});
      }
    }
    log(`${width}x${height}`, results);
    await expect(page.locator('[aria-label="Questions"] [role="tab"]')).toHaveCount(TABS.length);   // Q4 merged into Reference
    for (const q of TABS) {
      const m = results[q];
      expect(m, `${q} exists`).toBeTruthy();
      expect(m.hidden, `${q}: question view hides ${m.hidden} px behind an inner scroll`).toBeLessThanOrEqual(0);
      expect(m.sideways, `${q}: sideways scroll`).toBe(false);
      expect(m.pageTall, `${q}: page scroll`).toBe(false);
      expect(m.longest.words, `${q}: longest visible text block "${m.longest.text}"`).toBeLessThanOrEqual(12);
      expect(m.clipped, `${q}: cut labels or values`).toEqual([]);
      expect(m.overfull, `${q}: cards hiding content`).toEqual([]);
      expect(m.sizes.filter(s => ![12, 14, 16, 20].includes(s)), `${q}: font sizes ${m.sizes.join(', ')} (${m.offScale.join(' | ')})`).toEqual([]);
      // the owner's sizes (1366x768 laptop, 1673x908 desk) hold the 15 % goal; 1920x1080 is checked with a looser bound
      expect(m.blank, `${q}: blank share of the main content row`).toBeLessThanOrEqual(width === 1920 ? 0.25 : 0.15);
    }
  });
}

test('T-895 each question answers above the fold at 1366x768: key facts and its visual fully visible', async ({page}) => {
  await open(page, 1366, 768);
  for (const q of TABS) {
    await ask(page, q);
    for (const id of ['mi-facts', 'mi-visual']) {
      const box = await page.locator(`#mi-question-view [data-testid="${id}"]`).first().boundingBox();
      expect(box, `${q} ${id}`).toBeTruthy();
      expect(box!.y + box!.height, `${q} ${id} bottom inside the window`).toBeLessThanOrEqual(768);
      expect(box!.height, `${q} ${id} drawn`).toBeGreaterThan(20);
    }
  }
});

test('T-895 build-up reads with a glyph and a word in every cell, and the window is named', async ({page}) => {
  await open(page, 1366, 768);
  await ask(page, 'q2');
  const cells = page.locator('[data-viz="buildup-grid"] [data-cell]');
  await expect(cells).toHaveCount(6);   // fixture: 3 ATM ±2 strikes × CE / PE
  for (const c of await cells.all()) expect((await c.innerText()).trim()).toMatch(/^[◆▼◇△□]\s?\p{L}/u);
  await expect(page.locator('[data-mi-card="buildup"] h3')).toContainText('since 09:15 today');
  await expect(page.locator('[data-card="buildup"]')).toContainText('since 09:15');
});

test('T-895 phone 390: no sideways scroll, short text, the ladder and the questions stack', async ({page}) => {
  await open(page, 390, 844);
  for (const q of TABS) {
    await ask(page, q);
    const m = await measure(page);
    expect(m.sideways, `${q}: sideways`).toBe(false);
    expect(m.longest.words, `${q}: "${m.longest.text}"`).toBeLessThanOrEqual(12);
  }
  await expect(page.getByTestId('mi-ladder').locator('[data-strike]').first()).toBeVisible();
});

test('T-895 cards in columns: no content card wider than two thirds of the content row; each card has a title and a freshness chip or tag', async ({page}) => {
  for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
    await open(page, width, height);
    for (const q of TABS) {
      await ask(page, q);
      const cards = await page.evaluate(() => {
        const row = document.querySelector('[data-testid="mi-content-row"]')!.getBoundingClientRect();
        return [...document.querySelectorAll('[data-testid="mi-content-row"] [data-mi-card], [data-testid="mi-ladder"]')].map(c => ({
          name: c.getAttribute('data-mi-card') || 'ladder', share: c.getBoundingClientRect().width / row.width,
          titled: Boolean(c.querySelector('h2, h3')), fresh: Boolean(c.querySelector('[data-fresh]')),
        }));
      });
      expect(cards.length, `${q} cards`).toBeGreaterThanOrEqual(2);
      for (const c of cards) {
        expect(c.share, `${width} ${q} ${c.name} width share`).toBeLessThanOrEqual(0.66);
        expect(c.titled, `${q} ${c.name} title`).toBe(true);
        if (c.name !== 'more') expect(c.fresh, `${q} ${c.name} freshness`).toBe(true);
      }
    }
  }
});

test('T-895 every question card shows its freshness; IV is labelled MODEL where it is drawn', async ({page}) => {
  await open(page, 1366, 768);
  const FRESH = /^[●⏸◷✕◌?◆]\s?(LIVE|STALE|CLOSED|MODEL|UNAVAILABLE|LOADING|NOT LIVE|UNCHECKED|N\/A)\b/;
  for (const q of TABS) {
    await ask(page, q);
    const chip = page.locator('#mi-question-view [data-mi-card="answer"] [data-fresh]').first();
    await expect(chip, `${q} freshness`).toBeVisible();
    expect((await chip.innerText()).trim()).toMatch(FRESH);
  }
  await ask(page, 'q3');
  await expect(page.locator('[data-viz="iv-smile"]')).toBeVisible();
  await expect(page.locator('[data-mi-card="iv"] [data-fresh]')).toHaveText('◆ MODEL');
});

test('T-895 no directional word (BULLISH / BEARISH) renders above 14 px, and the paper bot is gone', async ({page}) => {
  for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
    await open(page, width, height);
    for (const q of TABS) {
      await ask(page, q);
      const big = await page.evaluate(() => [...document.querySelectorAll('[data-testid="market-insight-screen"] *')].filter(node => {
        const el = node as HTMLElement;
        const own = [...el.childNodes].filter(c => c.nodeType === 3).map(c => c.textContent || '').join(' ');
        return /\b(BULLISH|BEARISH)\b/i.test(own) && el.checkVisibility() && parseFloat(getComputedStyle(el).fontSize) > 14;
      }).map(el => `${parseFloat(getComputedStyle(el).fontSize)}px "${(el.textContent || '').trim().slice(0, 40)}"`));
      expect(big, `${width} ${q}: large directional text`).toEqual([]);
    }
  }
  await ask(page, 'ref');
  await expect(page.locator('[data-direction]')).toHaveText('score leans bullish · not measured');
  await expect(page.getByTestId('market-insight-screen')).not.toContainText(/Smart trade bot|paper trading/i);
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

// T-1053 (owner 18 Oct: "index moves has 4 indices for which chart was preferred instead of just details"): each row of
// All indices on the Index move question draws that index's own day line (5-minute closes, the Dashboard tiles' reader).
test('T-1053 Index move: every index row carries its own day chart', async ({page}) => {
  const asked: string[] = [];
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);   // the catch-all first: the candle route below wins (Playwright tries the newest route first)
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => {
    const symbol = new URL(route.request().url()).searchParams.get('symbol') || '';
    asked.push(symbol);
    const closes = Array.from({length: 40}, (_, i) => ({time: 1760000000 + i * 300, close: 100 + Math.sin(i / 5) * 3 + (symbol === 'BANKNIFTY' ? -i * 0.1 : i * 0.1)}));
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({symbol, candles: closes})});
  });
  await page.goto('/market-insight');
  await expect(page.locator('[data-card="spot"]')).toContainText('25,010.5', {timeout: 30_000});
  await ask(page, 'q5');
  const rows = page.locator('#mi-question-view [data-symbol]');
  await expect(rows).toHaveCount(4);
  for (const symbol of ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY']) {
    await expect(page.locator(`#mi-question-view [data-symbol="${symbol}"] svg[data-testid="idx-spark"][data-state="line"]`), symbol).toBeVisible();
  }
  expect([...new Set(asked)].sort()).toEqual(['BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTY']);
});

// T-1062 (owner 19 Oct, from the friend's whole-day replay): an option alert opens Price vs OI on its day and strike with
// the alert minute pinned on every chart and in the hover card (fixture series).
test('T-1062 an alert link opens Price vs OI at the alert day, strike and minute', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  const asked: string[] = [];
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/market-insight/price-vs-oi/dates/NIFTY*', route => route.fulfill(json({dates: ['2026-10-16', '2026-10-15']})));
  await page.route('**/api/market-insight/price-vs-oi/data/NIFTY*', route => {
    const u = new URL(route.request().url());
    asked.push(`${u.searchParams.get('trade_date')}|${u.searchParams.get('strike')}`);
    const series = ['09:15', '10:14', '10:15', '10:16', '15:29'].map((time, i) => ({time, ce_price: 100 + i, pe_price: 90 - i, straddle_price: 190, pcr: 1 + i / 10,
      ce_oi: 1_000_000 + i * 1000, pe_oi: 1_200_000, ce_oi_chg: i * 1000, pe_oi_chg: 500 * i}));
    return route.fulfill(json({symbol: 'NIFTY', trade_date: '2026-10-16', strike: 23150, atm_strike: 23150, spot_price: 23146, interval: 1, series,
      latest: series.at(-1), available_strikes: [23100, 23150, 23200], expiry_dates: ['2026-10-20'], status: 'OK'}));
  });
  await page.goto('/market-insight?view=pvo&index=NIFTY&date=2026-10-16&strike=23150CE&at=10:15');
  await expect(page.getByTestId('pvo-pinned')).toContainText('HISTORICAL · alert at 10:15', {timeout: 30_000});
  await expect(page.getByLabel('Price vs OI date')).toHaveValue('2026-10-16');
  expect(asked).toContain('2026-10-16|23150');
  await expect(page.getByText('🕒 10:15')).toBeVisible();   // the hover card sits on the alert minute
});
