import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

// T-1171, owner 21 Oct 2026: "on mobile in chrome browser, the UI was only looking good when i zoom out 50%". Root cause:
// phones and short landscape screens kept the desktop fixed-height box with a pinned 49 px bar and a pinned 131-175 px
// footer, so each page got 136-416 px and scrolled inside that slot. Now the page scrolls as one document: the top bar
// stays pinned, the footer follows the content. Fails on the old shell: content 416 px at 360x640, 136 px at 740x360.
// T-1399 (one layout): the footer is gone; on the phone the index ticker sits under the bar and the Alert box is a bottom
// bar, so the page gets everything between them; from 780 px the rail sits beside the page. Same checks, new zones.
// T-2116 (owner 29 Oct): the Market strip is under the header on every width and the alerts rail is closed (no bottom
// bar), so the page gets everything under the header + strip.
const PAGES = ['/dashboard', '/orchestrator', '/personal-trades', '/market-insight', '/chart', '/system?tab=ai', '/news', '/backtesting', '/system', '/development', '/portfolio'];
const SIZES = [[360, 640], [412, 780], [740, 360], [915, 412]] as const;

for (const [width, height] of SIZES) {
  test(`T-1171 every page gets the whole screen under the bar and scrolls as one page at ${width}x${height}`, async ({page}) => {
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
      const header = page.getByTestId('shell-header');
      await expect(header).toBeVisible();
      await expect(page.getByTestId('alert-box')).toBeAttached();   // T-1655: the live box (its rules come after the first paint)
      const m = await page.evaluate(() => {
        const bar = document.querySelector('[data-testid="shell-header"]')!.getBoundingClientRect();
        const content = document.querySelector('[data-shell="app"] .app-content') as HTMLElement;
        // the Market strip is the one other fixed zone (every width); no Alert bottom bar any more
        const ticker = document.querySelector('[data-testid="market-panel"]')!.getBoundingClientRect().height;
        const alertBar = document.querySelectorAll('[data-testid="alert-bar"]').length;
        const help = document.querySelector('[data-testid="alert-box"] [aria-label="About this page"]')?.getBoundingClientRect();   // T-1576: in the rail foot
        return {bar: bar.height + ticker, alertBar, content: content.getBoundingClientRect().height,
          footers: document.querySelectorAll('[data-shell="app"] > footer, [data-shell="app"] > div > footer').length,
          docW: document.documentElement.scrollWidth, helpBottom: help ? help.bottom : 0};
      });
      if (m.content < height - m.bar - 1) problems.push(`${path}: page gets ${Math.round(m.content)} px of a ${height - m.bar} px screen under the bar`);
      if (m.alertBar) problems.push(`${path}: the retired Alert bottom bar is back`);
      if (m.footers) problems.push(`${path}: a footer is back`);
      if (m.docW > width + 1) problems.push(`${path}: page ${m.docW} px wide in ${width} px`);
      if (m.helpBottom > height + 1) problems.push(`${path}: help button below the screen`);
      await page.mouse.wheel(0, 400);
      await expect.poll(() => header.evaluate(el => Math.round(el.getBoundingClientRect().top)), {message: `${path}: top bar stays pinned`}).toBe(0);
    }
    expect(problems, problems.join('\n')).toEqual([]);
  });
}
