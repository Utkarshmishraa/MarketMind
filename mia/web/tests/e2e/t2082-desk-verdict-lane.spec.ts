import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';
import stock from '../fixtures/t2082-oct27-stock.json';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
for (const [width, height] of [[384, 800], [1197, 900], [1366, 768], [1920, 1080]]) {
  test.describe(`${width}x${height}`, () => {
    test.use({viewport: {width, height}, hasTouch: width === 384, isMobile: width === 384});
    test('T-2082 the stamped Skip stock is visible in Watch only, outside Ready to take', async ({page}) => {
      await openNew(page, fx, {fixedTime: new Date('2026-10-27T11:05:00+05:30'), override: u =>
        u.pathname.endsWith('/monitor') ? {...fx.snapshot, active: [], waiting: [], alerts: [],
          queue: {items: [stock], held: [], blocked: [], hard_to_exit: [], notices: [], watch: []}} : undefined});
      await readyNew(page);
      if (width === 384) await page.getByTestId('desk-phone-tabs').getByRole('button', {name: /^Ideas/}).click();
      const row = page.locator('[data-testid="desk-row"][data-key="q:oct27-stock-skip"]');
      await expect(page.locator('section[data-lane="decide"] [data-key="q:oct27-stock-skip"]')).toHaveCount(0);
      await expect(page.locator('section[data-lane="watch"] [data-key="q:oct27-stock-skip"]')).toHaveCount(1);
      await row.scrollIntoViewIfNeeded();
      await expect(row.getByTestId('idea-status')).toHaveText('Skip');
      expect(await row.evaluate(n => n.scrollWidth <= n.clientWidth)).toBe(true);
      await row.click();
      await expect(page.getByTestId('react-desk')).toHaveAttribute('data-case', 'q:oct27-stock-skip');
    });
  });
}
