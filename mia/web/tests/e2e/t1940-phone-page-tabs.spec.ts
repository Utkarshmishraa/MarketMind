import {expect, test} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

const pages = [
  ['/dashboard', 'Dashboard'],
  ['/orchestrator', 'Desk'],
  ['/personal-trades', 'Trades'],
  ['/market-insight', 'Options'],
  ['/chart', 'Charts'],
  ['/ai/news', 'News'],
  ['/backtesting', 'Backtest'],
  ['/system?tab=ai', 'System'],
] as const;

for (const [width, height] of [[360, 780], [698, 821], [821, 900]] as const) {
  test(`T-1940 global page tabs stay visible and reachable at ${width}px`, async ({page}) => {
    test.setTimeout(120_000);
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.setViewportSize({width, height});

    for (const [path, label] of pages) {
      await page.goto(path);
      const header = page.getByTestId('shell-header');
      const nav = header.getByRole('navigation', {name: 'Pages'});
      await expect(nav).toBeVisible();
      await expect(header.getByRole('button', {name: 'Open page menu'})).toBeHidden();
      await expect(nav.getByRole('link')).toHaveCount(8);
      const active = nav.getByRole('link', {name: label, exact: true});
      await expect(active).toHaveAttribute('aria-current', 'page');

      const visible = await page.evaluate(() => {
        const nav = document.querySelector('[data-testid="shell-header"] nav[aria-label="Pages"]')!;
        const active = nav.querySelector('[aria-current="page"]')!;
        const n = nav.getBoundingClientRect(), a = active.getBoundingClientRect();
        return {nav: {left: n.left, right: n.right, width: n.width, scrollWidth: nav.scrollWidth},
          active: {left: a.left, right: a.right, height: a.height}, docWidth: document.documentElement.scrollWidth};
      });
      expect(visible.active.height, `${label} is at least 44px tall`).toBeGreaterThanOrEqual(44);
      expect(visible.active.left, `${label} is scrolled into view`).toBeGreaterThanOrEqual(visible.nav.left - 1);
      expect(visible.active.right, `${label} is scrolled into view`).toBeLessThanOrEqual(visible.nav.right + 1);
      expect(visible.docWidth, 'the page itself never scrolls sideways').toBeLessThanOrEqual(width);

      await nav.evaluate((el) => { el.scrollLeft = el.scrollWidth; });
      const last = await nav.getByRole('link', {name: 'System', exact: true}).boundingBox();
      const navBox = await nav.boundingBox();
      expect(last!.x, 'the final page tab can be reached by scrolling the tab strip').toBeGreaterThanOrEqual(navBox!.x - 1);
      expect(last!.x + last!.width, 'the final page tab remains inside the tab strip').toBeLessThanOrEqual(navBox!.x + navBox!.width + 1);
    }
  });
}
