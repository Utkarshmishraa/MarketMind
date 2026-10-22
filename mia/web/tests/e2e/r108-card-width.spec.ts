import {test, expect} from './support/test';

const PAGES = [
  ['/dashboard', 'Dashboard'],
  ['/personal-trades', 'Trades'],
  ['/market-insight', 'Insight'],
  ['/chart', 'Charts'],
  ['/ai', 'AI'],
  ['/portfolio', 'Portfolio'],
  ['/backtesting', 'Backtest'],
  ['/system', 'System'],
  ['/development', 'Development'],
] as const;
const SIZES = [[1366, 768], [1673, 908]] as const;

for (const [width, height] of SIZES) {
  test(`R-108 every page content card stays within two-thirds at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-22T11:00:00+05:30'));

    for (const [path, name] of PAGES) {
      await page.goto(path);
      const content = page.locator('#shell-content');
      await expect(content, `${name} content`).toBeVisible();
      await page.waitForLoadState('networkidle');
      const measurements = await content.evaluate((root) => {
        const selectors = ['article', '[data-ui="card"]', '[data-card]', '[data-testid*="card"]'];
        const cards = new Set<Element>(selectors.flatMap((selector) => [...root.querySelectorAll(selector)]));
        // T-1009 splits the old full-width context band into vertical columns. Keep the pre-fix band detectable so
        // this guard fails against the old page, but measure each current column independently.
        root.querySelectorAll('[data-tour="band"]').forEach((band) => {
          const columns = band.querySelectorAll('[data-testid="mi-context-column"]');
          if (!columns.length) cards.add(band);
        });
        const contentWidth = root.getBoundingClientRect().width;
        return [...cards].filter((card) => card.getClientRects().length && !card.closest('[data-testid="r108-summary-strip"]'))
          .map((card) => {
            const rect = card.getBoundingClientRect();
            return {name: card.getAttribute('data-testid') || card.getAttribute('data-card') || card.tagName.toLowerCase(),
              ratio: rect.width / contentWidth};
          });
      });
      for (const card of measurements) {
        expect(card.ratio, `${name} ${card.name}: ${(card.ratio * 100).toFixed(1)}% of content width`).toBeLessThanOrEqual(0.667);
      }
    }
  });
}
