import {test, expect} from './support/test';
import {mockShell, SHELL_NOW} from './support/shell-fixtures';

// Physical tester portrait widths and their landscape widths; OnePlus width from the owner audit.
for (const [width, height] of [[384, 723], [411, 743], [781, 304], [806, 331], [698, 616]]) {
  test.describe(`T-2076 ${width}x${height} touch layout`, () => {
    test.use({viewport: {width, height}, hasTouch: true, isMobile: true});
    test('main page navigation sits above the sub-tabs and both can be scrolled', async ({page}) => {
      await page.clock.setFixedTime(SHELL_NOW);
      await mockShell(page);
      for (const path of ['/personal-trades?tab=history', '/backtesting?tab=my-strategies', '/system?tab=storage']) {
        await page.goto(path);
        const header = page.getByTestId('shell-header');
        const main = header.getByRole('navigation', {name: 'Pages', exact: true});
        const tabs = header.getByTestId('page-tabs');
        await expect(main).toBeVisible();
        await expect(tabs).toBeVisible();
        const a = await main.boundingBox(), b = await tabs.boundingBox();
        expect(a!.y + a!.height, `${path}: main navigation is above sub-tabs`).toBeLessThanOrEqual(b!.y + 1);
        const controls = await header.getByTestId('shell-header-end').boundingBox();
        expect(controls!.y, 'header controls stay below the browser bar').toBeGreaterThanOrEqual(0);
        expect(controls!.y + controls!.height).toBeLessThanOrEqual(b!.y + 1);
        for (const nav of [main, tabs]) {
          const links = nav.getByRole('link');
          const last = links.last();
          await last.scrollIntoViewIfNeeded();
          const r = await last.boundingBox(), n = await nav.boundingBox();
          expect(r!.x).toBeGreaterThanOrEqual(n!.x - 1);
          expect(r!.x + r!.width).toBeLessThanOrEqual(n!.x + n!.width + 1);
          expect(r!.height).toBeGreaterThanOrEqual(44);
        }
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
      }
    });
  });
}
