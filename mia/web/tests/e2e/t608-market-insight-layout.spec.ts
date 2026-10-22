import {test, expect, type Page} from './support/test';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

// T-608 + current follow-up: one Insight layout, full OI strike-table visibility, and the OI visual uses its panel height.
// SIMULATED payloads only (tests/market-insight-fixtures.js): every backend request is answered here and anything
// unmocked fails closed, so no live market data is read. The clock is fixed to a trading-day session time.
// Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t608-market-insight-layout   (the gate: bash scripts/client-e2e.sh)
// MI_SHOTS=<dir> (and MI_TAG=before|after) also writes the 1536x730 and 1673x908 screenshots.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

async function mockInsight(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-608 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/api/market-insight/context*', route => route.fulfill(json(F.CONTEXT_CONFIG)));
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
}

/** Elements that scroll sideways (overflow-x auto/scroll with hidden content), and whether the document is wider than the window. */
async function sideways(page: Page) {
  return page.evaluate(() => {
    const out: string[] = [];
    document.querySelectorAll('body *').forEach(el => {
      const e = el as HTMLElement, ox = getComputedStyle(e).overflowX;
      // closed <details> folds and closed drawers are not on screen (checkVisibility is false inside them)
      if ((ox === 'auto' || ox === 'scroll') && e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 0 && e.checkVisibility()) {
        out.push(`${e.tagName.toLowerCase()}.${String(e.className).slice(0, 60)} ${e.scrollWidth}>${e.clientWidth}`);
      }
    });
    return {out, docWide: document.documentElement.scrollWidth > innerWidth + 1, pageTall: document.documentElement.scrollHeight > innerHeight + 1};
  });
}

/** Largest unoccupied rectangle in the primary Insight surface; cards and charts count as useful visual content. */
async function emptyAreaRatio(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
    const r = root.getBoundingClientRect(), step = 8;
    const cols = Math.ceil(r.width / step), rows = Math.ceil(r.height / step);
    const grid = Array.from({length: rows}, () => new Uint8Array(cols));
    const mark = (box: DOMRect) => {
      if (box.width < 1 || box.height < 1) return;
      const x0 = Math.max(0, Math.floor((box.left - r.left) / step)), x1 = Math.min(cols - 1, Math.floor((box.right - r.left) / step));
      const y0 = Math.max(0, Math.floor((box.top - r.top) / step)), y1 = Math.min(rows - 1, Math.floor((box.bottom - r.top) / step));
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) grid[y][x] = 1;
    };
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.textContent?.trim()) continue;
      const range = document.createRange(); range.selectNodeContents(node);
      for (const box of range.getClientRects()) mark(box);
    }
    root.querySelectorAll('button, select, input, svg, canvas, [role="img"], [data-viz], [class*="card"]').forEach(el => mark(el.getBoundingClientRect()));
    const heights = new Array(cols).fill(0); let best = 0;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) heights[x] = grid[y][x] ? 0 : heights[x] + 1;
      const stack: number[] = [];
      for (let x = 0; x <= cols; x++) {
        const cur = x === cols ? 0 : heights[x];
        while (stack.length && heights[stack[stack.length - 1]] >= cur) {
          const top = stack.pop() as number, left = stack.length ? stack[stack.length - 1] + 1 : 0;
          best = Math.max(best, heights[top] * (x - left));
        }
        stack.push(x);
      }
    }
    return best * step * step / (innerWidth * innerHeight);
  });
}

const SIZES = [[1536, 730], [1366, 768], [1673, 908], [1280, 720]] as const;
const QUESTIONS = ['q1', 'q2', 'q3', 'q5', 'ref'];   // T-895: q4 (rule readings) merged into Reference

for (const [width, height] of SIZES) {
  test(`T-608 Market insight at ${width}x${height}: all questions visible, no sideways scroll, OI 33 / questions 67`, async ({page}) => {
    // RECURRING (T-608/T-618/T-627): Linux gate fonts are wider than the live-machine Segoe UI / IBM Plex Mono; wrapping
    // q4's long headings now gives the table intrinsic slack without shrinking numeric cells or hiding overflow.
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockInsight(page);
    await page.goto('/market-insight?mi=v1');   // legacy links must still land on the only supported (new) screen
    await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
    const cardWidths = await page.evaluate(() => {
      const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
      const contentWidth = root.clientWidth;
      const columns = [...root.querySelectorAll('[data-testid="mi-context-column"]')] as HTMLElement[];
      const panels = ['[data-testid="mi-content-row"] > [data-testid="mi-ladder"]', '[data-testid="mi-content-row"] > [data-testid="mi-panel"]']
        .map(selector => root.querySelector(selector) as HTMLElement);
      return [...columns, ...panels].map(node => {
        const selector = node.dataset.testid === 'mi-context-column' ? 'context column' : node.getAttribute('data-testid') || 'panel';
        return {selector, ratio: node.getBoundingClientRect().width / contentWidth};
      });
    });
    for (const item of cardWidths) expect(item.ratio, `${item.selector} stays within two-thirds`).toBeLessThanOrEqual(0.667);
    const emptyArea = await emptyAreaRatio(page);
    expect(emptyArea, `largest empty rectangle stays below 10% at ${width}x${height}`).toBeLessThanOrEqual(0.10);
    await expect(page.getByText('Back to old page', {exact: false})).toHaveCount(0);
    await expect(page.getByText('Use the new layout (v2)', {exact: false})).toHaveCount(0);
    await expect(page.getByRole('img', {name: /OI ladder/})).toBeVisible();   // T-895: the ladder replaced the butterfly
    await expect(page.locator('[data-testid="mi-ladder"] [data-strike]').first()).toBeVisible();

    const shots = process.env.MI_SHOTS;
    if (shots && ((width === 1536 && height === 730) || (width === 1673 && height === 908))) {
      await page.waitForTimeout(500);
      await page.screenshot({path: `${shots}/${process.env.MI_TAG || 'after'}-${width}x${height}.png`});
    }

    // 1. Every question button lies fully inside the viewport and is not clipped by its container.
    const tabs = await page.evaluate(() => {
      const rail = document.querySelector('[aria-label="Questions"]') as HTMLElement;
      const r = rail.getBoundingClientRect();
      return {railScroll: rail.scrollWidth > rail.clientWidth + 2, items: [...rail.querySelectorAll('button')].map(b => {
        const x = b.getBoundingClientRect();
        return {q: b.getAttribute('data-q'), name: b.getAttribute('aria-label') || b.textContent, left: x.left, right: x.right, top: x.top, bottom: x.bottom,
          inRail: x.left >= r.left - 1 && x.right <= r.right + 1 && x.top >= r.top - 1 && x.bottom <= r.bottom + 1,
          textClipped: [...b.querySelectorAll('span')].some(s => (s as HTMLElement).scrollWidth > (s as HTMLElement).clientWidth + 1)};
      })};
    });
    expect(tabs.railScroll, 'the question rail does not scroll sideways').toBe(false);
    expect(tabs.items.map(t => t.q)).toEqual(QUESTIONS);
    for (const t of tabs.items) {
      expect(t.left >= 0 && t.right <= width && t.top >= 0 && t.bottom <= height, `${t.q} inside the viewport`).toBe(true);
      expect(t.inRail, `${t.q} not clipped by the rail`).toBe(true);
      expect(t.textClipped, `${t.q} label not truncated`).toBe(false);
    }

    // 2. OI stays in one-third of the row; the question column takes the remaining two-thirds.
    const ratio = await page.evaluate(() => {
      const row = document.querySelector('[data-testid="mi-content-row"]')!.getBoundingClientRect();
      const oi = document.querySelector('[data-testid="mi-ladder"]')!.getBoundingClientRect();
      const fly = document.querySelector('[data-testid="mi-ladder"] [data-viz="oi-ladder"]')!.getBoundingClientRect();
      const strikes = [...document.querySelectorAll('[data-testid="mi-ladder"] [data-strike]')] as HTMLElement[];
      const first = strikes[0].getBoundingClientRect(), last = strikes[strikes.length - 1].getBoundingClientRect();
      return {width: oi.width / row.width, visualHeight: fly.height / oi.height, rowSpan: (last.bottom - first.top) / oi.height};
    });
    expect(ratio.width).toBeGreaterThanOrEqual(0.32);
    expect(ratio.width).toBeLessThanOrEqual(0.34);
    expect(ratio.visualHeight).toBeGreaterThanOrEqual(0.65);
    expect(ratio.rowSpan).toBeGreaterThanOrEqual(0.55);
    await expect(page.locator('[data-question="q1"] [data-drawer-launcher="oiTable"]')).toBeVisible();   // T-895: the strike table opens as a drawer

    // 3. The ladder stays readable at 30%: strike labels not clipped, both tracks drawn, values on hover (units and lots).
    const fly = await page.evaluate(() => {
      const rows = [...document.querySelectorAll('[data-testid="mi-ladder"] [data-strike]')] as HTMLElement[];
      return rows.map(r => {
        const label = r.querySelector('b') as HTMLElement;
        const bars = [...r.querySelectorAll('[data-side]')] as HTMLElement[];
        return {clipped: label.scrollWidth > label.clientWidth + 1, bars: bars.filter(b => b.getBoundingClientRect().width >= 40).length,
          titles: /CE [\d.]+ L \([\d,]+ lots\) · PE [\d.]+ L \([\d,]+ lots\)/.test(r.title)};
      });
    });
    expect(fly.length).toBeGreaterThan(0);
    for (const r of fly) { expect(r.clipped).toBe(false); expect(r.bars).toBe(2); expect(r.titles).toBe(true); }

    // 4. Every question view: no element scrolls sideways, the page stays one screen, the document is not wider.
    for (const q of QUESTIONS) {
      await page.locator(`[aria-label="Questions"] [data-q="${q}"]`).click();
      await expect(page.locator(`[data-question="${q}"]`)).toBeVisible();
      await page.waitForTimeout(300);
      if (shots && q === 'q3' && width === 1536) {
        await page.locator('[data-viz="liquidity"]').scrollIntoViewIfNeeded();
        await page.screenshot({path: `${shots}/${process.env.MI_TAG || 'after'}-${width}x${height}-liquidity.png`});
      }
      const s = await sideways(page);
      expect(s.out, `${q}: elements scrolling sideways`).toEqual([]);
      expect(s.docWide, `${q}: document wider than the viewport`).toBe(false);
      expect(s.pageTall, `${q}: page-level vertical scroll`).toBe(false);
    }
  });
}

test('T-1009 Insight columns stay within two-thirds of the content width on a phone', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  const widths = await page.evaluate(() => {
    const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
    const width = root.clientWidth;
    const columns = [...root.querySelectorAll('[data-testid="mi-context-column"]')] as HTMLElement[];
    const panels = ['[data-testid="mi-content-row"] > [data-testid="mi-ladder"]', '[data-testid="mi-content-row"] > [data-testid="mi-panel"]']
      .map(selector => root.querySelector(selector) as HTMLElement);
    return [...columns, ...panels].map(element => {
      const selector = element.dataset.testid === 'mi-context-column' ? 'context column' : element.getAttribute('data-testid') || 'panel';
      return {selector, ratio: element.getBoundingClientRect().width / width};
    });
  });
  for (const item of widths) expect(item.ratio, `${item.selector} stays within two-thirds`).toBeLessThanOrEqual(0.667);
});

test('T-608 question tabs work from the keyboard (arrow keys, Home, End)', async ({page}) => {
  await page.setViewportSize({width: 1536, height: 730});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  await page.goto('/market-insight');
  const first = page.getByRole('tab', {name: 'Where is open interest concentrated?'});
  await expect(first).toHaveAttribute('aria-selected', 'true');
  await first.focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('tab', {name: 'Who is building positions?'})).toBeFocused();
  await expect(page.getByRole('tab', {name: 'Who is building positions?'})).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('End');
  await expect(page.getByRole('tab', {name: /Reference/})).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('ArrowRight');
  await expect(first).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('ArrowLeft');
  await expect(page.getByRole('tab', {name: /Reference/})).toBeFocused();
});

// T-618 visual regression: Market insight on tests/market-insight-fixtures.js (fixed clock, every backend mocked).
for (const [width, height] of VISUAL_SIZES) {
  test(`visual: market insight v2 at ${width}x${height}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockInsight(page);
    await page.goto('/market-insight');
    await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
    await expect(page.locator('[data-testid="mi-ladder"] [data-strike]').first()).toBeVisible();
    await expectScreen(page, `market-insight-v2-${width}x${height}`);
  });
}
