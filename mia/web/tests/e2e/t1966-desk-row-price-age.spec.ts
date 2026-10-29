import {test, expect} from './support/test';
import {T0, startDeskFixture, openNew, readyNew, type DeskFixture} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

async function openPositionAtAge(page: import('@playwright/test').Page, ageSeconds: number) {
  const monitor = JSON.parse(JSON.stringify(fx.snapshot)) as Record<string, any>;
  monitor.active[0] = {...monitor.active[0], price_state: 'live', price_at: new Date(T0 - ageSeconds * 1000).toISOString(),
    price_answered_at: T0 - ageSeconds * 1000, ltp: 110};
  await openNew(page, fx, {fixedTime: new Date(T0), override: u => u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? monitor : undefined});
  await readyNew(page);
  const row = page.locator('[data-testid="desk-row"][data-key="pos:p0"]');
  return {price: row.locator('[data-field="line2"]'), age: row.locator('[data-testid="desk-price-age"]')};
}

test('T-1966: an old Tracker price keeps the last-trade word and shows its age separately', async ({page}) => {
  const {price, age} = await openPositionAtAge(page, 8);
  await expect(price).toContainText('last trade');
  await expect(price).not.toContainText(/\blive\b/);
  await expect(age).toHaveText('8 s old');
});

test('T-1966: a Tracker price within five seconds remains live without a separate age', async ({page}) => {
  const {price, age} = await openPositionAtAge(page, 4);
  await expect(price).toContainText('live');
  await expect(age).toHaveCount(0);
});
