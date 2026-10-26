import {expect, test} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths, T0} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(async () => noFramedDeskPaths(fx));
test.use({viewport: {width: 384, height: 723}, hasTouch: true, isMobile: true, timezoneId: 'Asia/Kolkata'});

test('T-2075 Desk Watching keeps numeric values and state cells on one readable line', async ({page}) => {
  await openNew(page, fx, {fixedTime: new Date(T0)});
  await readyNew(page);
  await page.getByTestId('desk-watching-open').click();

  const table = page.locator('.ui-drawer[data-open="true"] table[data-kind="dv-watchtable"]');
  await expect(table).toBeVisible();
  const cells = await table.locator('tbody tr').evaluateAll(rows => rows.map(row =>
    [row.querySelector('td:nth-child(4)'), row.querySelector('td:nth-child(5)')].map(cell => {
      const style = getComputedStyle(cell!);
      return {
        text: cell?.textContent?.trim(),
        whiteSpace: style.whiteSpace,
        clientWidth: cell?.clientWidth ?? 0,
        scrollWidth: cell?.scrollWidth ?? 0,
      };
    })));

  expect(cells.length, 'the simulated Watching table has rows').toBeGreaterThan(0);
  for (const row of cells) {
    for (const cell of row) {
      expect(cell.text, 'Value and State cells have visible content').toBeTruthy();
      expect(cell.whiteSpace, 'Value and State do not fragment into wrapped lines').toBe('nowrap');
      expect(cell.scrollWidth, `cell content fits its table column: ${cell.text}`).toBeLessThanOrEqual(cell.clientWidth + 1);
    }
  }
});
