import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

// Owner 21 Oct 2026: "Footer and header look like they are getting cut ... and too squeezed", "our UI should be responsive
// on all the screens". Every page at phone, tablet and laptop sizes: the top bar and the footer contain every item they
// hold (nothing sticks out or is clipped), and no page scrolls sideways. T-1399: the footer is gone; the header and the
// Market & status panel are checked. Fails on the old shell: from 1280 px the bar was
// 28 px and its items needed 34-38 px (19-23 items outside it on every page). Mocked data, fixed clock.
const PAGES = ['/dashboard', '/orchestrator', '/personal-trades', '/market-insight', '/chart', '/ai', '/ai/news', '/backtesting', '/system', '/development', '/portfolio'];
const SIZES = [[360, 780], [390, 844], [412, 915], [768, 1024], [1024, 768], [1280, 720], [1366, 768], [1536, 864], [1920, 1080]] as const;

for (const [width, height] of SIZES) {
  test(`T-1170 header and Market panel hold their items and no page scrolls sideways at ${width}x${height}`, async ({page}) => {
    test.setTimeout(120_000);
    const app = new URL(BASE_URL).origin;
    await page.clock.setFixedTime(new Date('2026-10-21T11:00:00+05:30'));
    await page.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.origin === app && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
      if (route.request().method() !== 'GET') return route.abort();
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
      for (const p of r) problems.push(`${path}: ${p}`);
    }
    expect(problems, problems.join('\n')).toEqual([]);
  });
}
