// The largest empty rectangle inside a page root, as a share of the viewport (no text, control, chart or table in it).
// Shared by the Holdings one-screen tests (t595, t1604); a page passes its root selector.
import type {Page} from '@playwright/test';

export async function emptyAreaRatio(page: Page, rootSelector = 'main[data-testid="portfolio-page"]') {
  return page.evaluate(sel => {
    const root = document.querySelector(sel) as HTMLElement;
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
    // Kite tiles or the replacement scrollable holdings table, the allocation visual, and the folded no-import card are semantic surfaces.
    root.querySelectorAll('button, select, input, svg, [role="img"], [data-testid="kite-holding-tile"], [data-testid="kite-holding-tiles"], [data-testid="portfolio-empty-import"]').forEach(el => mark(el.getBoundingClientRect()));
    const heights = new Array(cols).fill(0); let best = 0;
    let bestBox: {left: number; top: number; width: number; height: number} | null = null;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) heights[x] = grid[y][x] ? 0 : heights[x] + 1;
      const stack: number[] = [];
      for (let x = 0; x <= cols; x++) {
        const cur = x === cols ? 0 : heights[x];
        while (stack.length && heights[stack[stack.length - 1]] >= cur) {
          const top = stack.pop() as number, left = stack.length ? stack[stack.length - 1] + 1 : 0;
          const area = heights[top] * (x - left);
          if (area > best) {
            best = area;
            bestBox = {left: left * step, top: (y - heights[top] + 1) * step,
              width: (x - left) * step, height: heights[top] * step};
          }
        }
        stack.push(x);
      }
    }
    return {ratio: best * step * step / (innerWidth * innerHeight), box: bestBox};
  }, rootSelector);
}
