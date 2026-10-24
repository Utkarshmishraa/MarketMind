import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {mockShell} from './support/shell-fixtures';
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
  // the shell's reads (Market & status panel, Alert box) and the index prices of "<index> today" come from the shell
  // fixtures, so the page and its baselines show fixture data, not "not readable yet"; anything unmocked answers 503
  await mockShell(page, {indices: F.INDICES});
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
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
// T-1394 port (spec 6.4): the question rail is gone; each question is a card on the one screen (q1 is the detail of "What
// this means", opened from its title). The card that holds each question:
const CARD: Record<string, string> = {q1: 'means', q2: 'change', q3: 'liquidity', q5: 'move', ref: 'ref'};

for (const [width, height] of SIZES) {
  test(`T-608 Market insight at ${width}x${height}: all questions visible, no sideways scroll, OI 30 / questions 70`, async ({page}) => {
    // RECURRING (T-608/T-618/T-627): Linux gate fonts are wider than the live-machine Segoe UI / IBM Plex Mono; wrapping
    // q4's long headings now gives the table intrinsic slack without shrinking numeric cells or hiding overflow.
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockInsight(page);
    await page.goto('/market-insight?mi=v1');   // legacy links must still land on the only supported (new) screen
    await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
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

    // 1. Every question's card lies fully inside the viewport and its title is not truncated (was: the question tabs).
    const cards = await page.evaluate(ids => ids.map(id => {
      const card = document.querySelector(`[data-card="${id}"]`) as HTMLElement | null;
      if (!card) return {id, found: false, inView: false, titleClipped: true};
      const x = card.getBoundingClientRect(), title = card.querySelector('.ui-card-title') as HTMLElement;
      return {id, found: true, inView: x.left >= 0 && x.right <= innerWidth && x.top >= 0 && x.bottom <= innerHeight,
        titleClipped: title.scrollWidth > title.clientWidth + 1};
    }), QUESTIONS.map(q => CARD[q]));
    for (const c of cards) {
      expect(c.found, `${c.id} card is on the page`).toBe(true);
      expect(c.inView, `${c.id} card inside the viewport`).toBe(true);
      expect(c.titleClipped, `${c.id} title not truncated`).toBe(false);
    }

    // 2. The OI ladder is one column of the card grid and its strikes fill the card (the template sets the column count;
    // was "28-32 % of the content row": layout values live in mia/config/ui/layout.json, owner 22 Oct).
    const ratio = await page.evaluate(() => {
      const grid = document.querySelector('[data-testid="market-insight-screen"] .ui-grid') as HTMLElement;
      const cols = Number(grid.getAttribute('data-grid-cols')) || 3;
      const card = document.querySelector('[data-card="ladder"]')!.getBoundingClientRect();
      const oi = document.querySelector('[data-testid="mi-ladder"]')!.getBoundingClientRect();
      const fly = document.querySelector('[data-testid="mi-ladder"] [data-viz="oi-ladder"]')!.getBoundingClientRect();
      const strikes = [...document.querySelectorAll('[data-testid="mi-ladder"] [data-strike]')] as HTMLElement[];
      const first = strikes[0].getBoundingClientRect(), last = strikes[strikes.length - 1].getBoundingClientRect();
      return {share: card.width / grid.getBoundingClientRect().width, oneColumn: 1 / cols,
        visualHeight: fly.height / oi.height, rowSpan: (last.bottom - first.top) / oi.height};
    });
    expect(Math.abs(ratio.share - ratio.oneColumn), `ladder card ${ratio.share} of the grid, one column ${ratio.oneColumn}`).toBeLessThanOrEqual(0.03);
    expect(ratio.visualHeight).toBeGreaterThanOrEqual(0.65);
    expect(ratio.rowSpan).toBeGreaterThanOrEqual(0.55);
    await expect(page.locator('[data-card="tools"] [data-drawer-launcher="oiTable"]')).toBeVisible();   // T-895: the strike table opens as a drawer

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

    // 4. Every question card on the one screen, and q1's detail drawer: no element scrolls sideways, the page stays one
    // screen, the document is not wider.
    // card fit (23 Oct): a card shows its answer's facts; the whole view is the card's drawer (replaces: the full view visible in the card)
    for (const q of QUESTIONS.filter(x => x !== 'q1')) {
      await expect(page.locator(`[data-card="${CARD[q]}"] [data-question-compact="${q}"]`), `${q} facts in its card`).toBeVisible();
      await expect(page.locator(`[data-card="${CARD[q]}"] [data-question="${q}"]`), `${q} full view is not in the card`).toHaveCount(0);
    }
    for (const q of QUESTIONS.filter(x => x !== 'q1')) {
      await page.locator(`[data-card="${CARD[q]}"] .ui-card-title`).click();
      await expect(page.locator(`.ui-drawer[data-open="true"] [data-question="${q}"]`), `${q} full view in its drawer`).toBeVisible();
      await page.waitForTimeout(300);
      const d = await sideways(page);
      expect(d.out, `${q} drawer: elements scrolling sideways`).toEqual([]);
      expect(d.docWide, `${q} drawer: document wider than the viewport`).toBe(false);
      await page.keyboard.press('Escape');
    }
    let s = await sideways(page);
    expect(s.out, 'cards: elements scrolling sideways').toEqual([]);
    expect(s.docWide, 'cards: document wider than the viewport').toBe(false);
    expect(s.pageTall, 'cards: page-level vertical scroll').toBe(false);
    if (shots && width === 1536) {
      await page.locator('[data-viz="liquidity"]').first().scrollIntoViewIfNeeded();
      await page.screenshot({path: `${shots}/${process.env.MI_TAG || 'after'}-${width}x${height}-liquidity.png`});
    }
    await page.locator('[data-card="means"] .ui-card-title').click();
    await expect(page.locator('.ui-drawer[data-open="true"] [data-question="q1"]')).toBeVisible();
    await page.waitForTimeout(300);
    s = await sideways(page);
    expect(s.out, 'q1: elements scrolling sideways').toEqual([]);
    expect(s.docWide, 'q1: document wider than the viewport').toBe(false);
    expect(s.pageTall, 'q1: page-level vertical scroll').toBe(false);
  });
}

// T-1394 port: the question tabs (arrow keys, Home, End) were retired with the question rail (spec 6.4: every question is a
// card). Kept: the questions are keyboard-operable: each card title is a button in the Tab order, Enter opens its detail
// drawer with focus inside, Esc closes it and returns focus to the title.
test('T-608 question cards work from the keyboard (Tab, Enter, Esc)', async ({page}) => {
  await page.setViewportSize({width: 1536, height: 730});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page);
  await page.goto('/market-insight');
  const title = page.locator('[data-card="change"] .ui-card-title');
  await expect(title).toBeVisible({timeout: 30_000});
  await page.locator('[data-card="ladder"] .ui-card-title').focus();
  for (let i = 0; i < 40 && !(await title.evaluate(el => el === document.activeElement)); i++) await page.keyboard.press('Tab');
  await expect(title, 'the next question card is reachable with Tab').toBeFocused();
  await page.keyboard.press('Enter');
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await expect(drawer).toBeVisible();
  await expect(drawer.locator('.ui-drawer-title')).toHaveText('Change in open interest today');
  await expect.poll(() => drawer.evaluate(el => el.contains(document.activeElement))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
  await expect(title).toBeFocused();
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
