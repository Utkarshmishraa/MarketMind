import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const HOLDINGS = [
  {symbol: 'RELIANCE', quantity: 3, settledQuantity: 2, t1Quantity: 1, pledgedQuantity: 1, avgPrice: 100, ltp: 125, pnl: 50, dayChangePct: 1.25},
  {symbol: 'INFY', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -0.5},
];
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mockPortfolio(page: Page) {
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1095 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/broker/kite/status', route => route.fulfill(json({connected: true})));
  await page.route('**/zerodha/holdings/manual', route => route.fulfill(json({rows: [], count: 0, source: 'manual-store', updatedAt: null, migratedAt: null, rupees: true})));
  await page.route('**/zerodha/holdings?*', route => route.fulfill(json(HOLDINGS)));
}

for (const [width, height] of [[1366, 768], [1920, 1080]] as const) {
  test(`T-1095 Trades › Holdings Kite table and allocation at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await mockPortfolio(page);
    await page.goto('/portfolio');

    const table = page.getByTestId('kite-holdings-table');
    const allocation = page.getByRole('img', {name: /Allocation of 2 Kite holdings/});
    const emptyImport = page.getByTestId('portfolio-empty-import');
    await expect(table).toBeVisible({timeout: 30_000});
    await expect(allocation).toBeVisible();
    await expect(emptyImport).toBeVisible();
    await expect(emptyImport.locator('summary')).toHaveText('No imported holdings yet. Kite holdings stay separate.');
    await expect(emptyImport).not.toHaveAttribute('open', '');

    const tableBox = await table.boundingBox();
    const allocationBox = await allocation.boundingBox();
    expect(tableBox, 'the Kite table has measurable geometry').not.toBeNull();
    expect(allocationBox, 'the allocation chart has measurable geometry').not.toBeNull();
    // T-1394 port (spec 6.3, Trades › Holdings): the allocation and the table share the "Kite holdings" card (allocation
    // first, then the table). Replaced: "table left of the allocation" (a layout value of the old page); kept: the two never
    // overlap and both sit inside that card.
    const overlap = !(tableBox!.x + tableBox!.width <= allocationBox!.x + 1 || allocationBox!.x + allocationBox!.width <= tableBox!.x + 1
      || tableBox!.y + tableBox!.height <= allocationBox!.y + 1 || allocationBox!.y + allocationBox!.height <= tableBox!.y + 1);
    expect(overlap, 'the Kite table and the allocation chart do not overlap').toBe(false);
    const card = page.locator('[data-card="kite"]');
    await expect(card.getByTestId('kite-holdings-table')).toHaveCount(1);
    await expect(card.getByRole('img', {name: /Allocation of 2 Kite holdings/})).toHaveCount(1);
    // the table fits its card (the gate on cfcd0612 measured its right edge at 1437 px in a 1366 px window)
    const fit = await card.evaluate(el => {
      const body = el.querySelector('.ui-card-body') as HTMLElement, t = el.querySelector('[data-testid="kite-holdings-table"]') as HTMLElement;
      const wrap = el.querySelector('[data-testid="kite-holding-tiles"]') as HTMLElement;
      return {bodyRight: body.getBoundingClientRect().right, tableRight: t.getBoundingClientRect().right,
        sideways: body.scrollWidth > body.clientWidth + 1 || wrap.scrollWidth > wrap.clientWidth + 1};
    });
    expect(fit.tableRight, `table inside its card ${JSON.stringify(fit)}`).toBeLessThanOrEqual(fit.bodyRight + 1);
    expect(fit.sideways, 'no sideways scroll inside the Kite holdings card').toBe(false);
    await expect(table.locator('tbody tr').nth(0)).toContainText('3 shares');
    const upRow = table.locator('tbody tr').nth(0), downRow = table.locator('tbody tr').nth(1);
    await expect(upRow.getByTestId('kite-market-value')).toHaveText('Market value ₹375.00');
    await expect(upRow.locator('td:nth-child(5)')).toHaveAttribute('data-dir', 'up');
    await expect(upRow.locator('td:nth-child(5)')).toContainText('+1.25%');
    await expect(upRow.locator('td:nth-child(6)')).toHaveAttribute('data-dir', 'up');
    await expect(upRow.locator('td:nth-child(6)')).toContainText('+₹50.00');
    await expect(downRow.locator('td:nth-child(5)')).toHaveAttribute('data-dir', 'down');
    await expect(downRow.locator('td:nth-child(5)')).toContainText('−0.50%');
    await expect(downRow.locator('td:nth-child(6)')).toHaveAttribute('data-dir', 'down');
    await expect(downRow.locator('td:nth-child(6)')).toContainText('−₹20.00');
  });
}
