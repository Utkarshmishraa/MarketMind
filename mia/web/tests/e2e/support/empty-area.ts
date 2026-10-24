// The largest empty rectangle inside a page root, as a share of the viewport (no text, control, chart or table in it).
// The one copy of this measure (T-1638): every one-screen spec (Portfolio, Holdings, Trades, Market Insight, Dashboard)
// imports it; tests/t1638-one-empty-area-measure.test.js fails when another file defines its own.
import type {Page} from '@playwright/test';

/** Always counted as content: text runs, controls and visuals. A page adds its own surfaces (tiles, rows, cards). */
const BASE_SURFACES = 'button, select, input, svg, canvas, [role="img"], [data-viz]';

export const PORTFOLIO_ROOT = 'main[data-testid="portfolio-page"]';
// Kite tiles or the replacement scrollable holdings table, and the folded no-import card are semantic surfaces.
export const PORTFOLIO_SURFACES = '[data-testid="kite-holding-tile"], [data-testid="kite-holding-tiles"], [data-testid="portfolio-empty-import"]';

export const TRADES_ROOT = '[data-testid="pt-page"]';
// The trade surfaces and compact KPI / ladder cards count as occupied, as the Portfolio check counts its tiles.
export const TRADES_SURFACES = '#pt-band, .ui-kpi, [data-testid="trade-row"], [data-testid="trade-head"], [data-testid="price-ladder"], [aria-label="Key figures"]';

export const INSIGHT_ROOT = '[data-testid="market-insight-screen"]';

export type EmptyAreaOptions = {
  /** Extra selectors counted as occupied, on top of text, controls and visuals. */
  surfaces?: string;
  /** Measure only the part of the root inside the viewport (the Dashboard's one-screen check). */
  viewportOnly?: boolean;
};

export async function emptyAreaRatio(page: Page, rootSelector = PORTFOLIO_ROOT,
  {surfaces = rootSelector === PORTFOLIO_ROOT ? PORTFOLIO_SURFACES : '', viewportOnly = false}: EmptyAreaOptions = {}) {
  return page.evaluate(({sel, occupied, clip}) => {
    const root = document.querySelector(sel) as HTMLElement;
    const r = root.getBoundingClientRect(), step = 8;
    const area = clip
      ? {left: Math.max(0, r.left), top: Math.max(0, r.top), right: Math.min(innerWidth, r.right), bottom: Math.min(innerHeight, r.bottom)}
      : {left: r.left, top: r.top, right: r.right, bottom: r.bottom};
    const cols = Math.ceil((area.right - area.left) / step), rows = Math.ceil((area.bottom - area.top) / step);
    const grid = Array.from({length: rows}, () => new Uint8Array(cols));
    const mark = (box: DOMRect) => {
      if (box.width < 1 || box.height < 1) return;
      const x0 = Math.max(0, Math.floor((box.left - area.left) / step)), x1 = Math.min(cols - 1, Math.floor((box.right - area.left) / step));
      const y0 = Math.max(0, Math.floor((box.top - area.top) / step)), y1 = Math.min(rows - 1, Math.floor((box.bottom - area.top) / step));
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) grid[y][x] = 1;
    };
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.textContent?.trim()) continue;
      const range = document.createRange(); range.selectNodeContents(node);
      for (const box of range.getClientRects()) mark(box);
    }
    root.querySelectorAll(occupied).forEach(el => mark(el.getBoundingClientRect()));
    // maximal empty rectangle (histogram method)
    const heights = new Array(cols).fill(0); let best = 0;
    let bestBox: {left: number; top: number; width: number; height: number} | null = null;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) heights[x] = grid[y][x] ? 0 : heights[x] + 1;
      const stack: number[] = [];
      for (let x = 0; x <= cols; x++) {
        const cur = x === cols ? 0 : heights[x];
        while (stack.length && heights[stack[stack.length - 1]] >= cur) {
          const top = stack.pop() as number, left = stack.length ? stack[stack.length - 1] + 1 : 0;
          const cells = heights[top] * (x - left);
          if (cells > best) {
            best = cells;
            bestBox = {left: left * step, top: (y - heights[top] + 1) * step,
              width: (x - left) * step, height: heights[top] * step};
          }
        }
        stack.push(x);
      }
    }
    return {ratio: best * step * step / (innerWidth * innerHeight), px: best * step * step, box: bestBox};
  }, {sel: rootSelector, occupied: surfaces ? `${BASE_SURFACES}, ${surfaces}` : BASE_SURFACES, clip: viewportOnly});
}
