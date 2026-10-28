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
    test('T-2084 triggered stock below entry has no contradictory not-triggered message', async ({page}) => {
      await openNew(page, fx, {fixedTime: new Date('2026-10-27T11:05:00+05:30'), override: u => u.pathname.endsWith('/monitor')
        ? {...fx.snapshot, active: [], waiting: [], alerts: [], queue: {items: [stock], held: [], blocked: [], hard_to_exit: [], notices: [], watch: []}} : undefined});
      if (width === 384) await page.getByTestId('desk-phone-tabs').getByRole('button', {name: /^Ideas/}).click();
      await readyNew(page);
      const row = page.locator('[data-testid="desk-row"][data-key="q:oct27-stock-skip"]');
      await row.scrollIntoViewIfNeeded();
      await expect(row).toContainText('triggered 09:30');
      await expect(row.getByTestId('not-triggered')).toHaveText('Below entry now - wait for 2,094.10 (share price)');
      await expect(row).not.toContainText('Not triggered');
      expect(await row.getByTestId('not-triggered').evaluate(n => n.scrollWidth <= n.clientWidth)).toBe(true);
    });
  });
}
