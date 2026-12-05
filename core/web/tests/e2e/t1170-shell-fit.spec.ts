import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {indicesBody, SHELL_NOW} from './support/shell-fixtures';
import {LAYOUT} from '../../lib/ui-layout.js';

// Owner 21 Oct 2026: "Footer and header look like they are getting cut ... and too squeezed", "our UI should be responsive
// on all the screens". Every page at phone, tablet and laptop sizes: the top bar and the footer contain every item they
// hold (nothing sticks out or is clipped), and no page scrolls sideways. T-1399: the footer is gone; the header and the
// Market & status panel are checked. Fails on the old shell: from 1280 px the bar was
// 28 px and its items needed 34-38 px (19-23 items outside it on every page). Mocked data, fixed clock.
const PAGES = ['/home', '/ideas', '/trades', '/option-chain', '/charts', '/ai', '/ai/news', '/research', '/system', '/development', '/trades?tab=holdings'];
const SIZES = [[360, 780], [390, 844], [412, 915], [768, 1024], [1024, 768], [1280, 720], [1366, 768], [1536, 864], [1673, 908], [1920, 1080]] as const;   // 1673: the owner's screen (T-985)

for (const [width, height] of SIZES) {
  test(`T-1170 header and Market panel hold their items and no page scrolls sideways at ${width}x${height}`, async ({page}) => {
    test.setTimeout(120_000);
    const app = new URL(BASE_URL).origin;
    await page.clock.setFixedTime(SHELL_NOW);
    await page.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.origin === app && !url.pathname.startsWith('/api/')) return route.continue();
      if (route.request().method() !== 'GET') return route.abort();
      if (url.pathname.endsWith('/api/ideas/market/indices')) return route.fulfill({json: indicesBody()});
      return route.fulfill({json: {mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN', indices: [], settings: [], jobs: [], alerts: []}});
    });
    await page.setViewportSize({width, height});
    const problems: string[] = [];
    for (const path of PAGES) {
      await page.goto(path);
      await expect(page.getByTestId('shell-header')).toBeVisible();
      await expect(page.getByTestId('market-panel')).toBeAttached();
      const r = await page.evaluate(() => {
        const out: string[] = [];
        for (const sel of ['[data-testid="shell-header"]', '[data-testid="market-panel"]']) {
          const bar = document.querySelector(sel)!, b = bar.getBoundingClientRect();
          if (bar.scrollHeight > bar.clientHeight + 1) out.push(`${sel} content ${bar.scrollHeight}px in ${bar.clientHeight}px`);
          const outside = [...bar.querySelectorAll('*')].filter(e => {
            const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
            if (!r.height || cs.position === 'fixed' || cs.visibility === 'hidden' || e.closest('[role="dialog"], #shell-pages, details[open]')) return false;
            return r.top < b.top - 1 || r.bottom > b.bottom + 1;
          });
          if (outside.length) out.push(`${sel}: ${outside.length} items outside, e.g. ${outside[0].tagName}.${String((outside[0] as HTMLElement).className || '').split(' ')[0]}`);
        }
        if (document.documentElement.scrollWidth > innerWidth + 1) out.push(`page ${document.documentElement.scrollWidth}px wide in ${innerWidth}px`);
        return out;
      });
      // T-985 (merged here by T-2307 from t985-system-page.spec.ts): the one System page fits the desktop screen (its
      // content box scrolls, never the document) from 1280 px
      if (path === '/system' && width >= 1280) {
        const doc = await page.evaluate(() => ({h: document.documentElement.scrollHeight, vh: innerHeight}));
        if (doc.h > doc.vh + 1) r.push(`document ${doc.h}px tall in a ${doc.vh}px screen (System cards must fit the desktop screen)`);
      }
      // T-3185 (owner 7 Nov: at 1366 the chips took a second header row and the index strip a second line): from the config's
      // one-row width the header and the strip each stay one row, on every page (the row heights are the config's). The
      // app's font is the system's: Segoe UI on the owner's PC, but DejaVu Sans here, about 15% wider. Liberation Sans has
      // Arial's widths, close to Segoe UI's, so this measures what the owner's screen draws.
      if (width >= LAYOUT.header.fold.oneRowFrom) {
        await page.addStyleTag({content: ":root { --font-sans: 'Liberation Sans', Arial, sans-serif !important; --font-mono: 'Liberation Mono', Consolas, monospace !important; }"});
        const rows = await page.evaluate(() => [document.querySelector('[data-testid="shell-header"]')!, document.querySelector('[data-testid="market-panel"]')!].map(e => e.getBoundingClientRect().height));
        if (rows[0] > LAYOUT.topH + 1) r.push(`header ${rows[0]}px tall, one row is ${LAYOUT.topH}px`);
        if (rows[1] > LAYOUT.stripH + 1) r.push(`index strip ${rows[1]}px tall, one line is ${LAYOUT.stripH}px`);
      }
      for (const p of r) problems.push(`${path}: ${p}`);
    }
    expect(problems, problems.join('\n')).toEqual([]);
  });
}
