import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const HOLDINGS = [
  {symbol: 'RELIANCE', quantity: 3, settledQuantity: 2, t1Quantity: 1, pledgedQuantity: 1, avgPrice: 100, ltp: 125, pnl: 50, dayChangePct: 1.25},
  {symbol: 'INFY', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -0.5},
];
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mockPortfolio(page: Page) {
  await page.addInitScript(() => localStorage.removeItem('athena_portfolio_holdings'));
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
  test(`T-1095 Portfolio cards align at ${width}x${height}`, async ({page}) => {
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
    expect(tableBox!.x + tableBox!.width).toBeLessThanOrEqual(allocationBox!.x + 1);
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
