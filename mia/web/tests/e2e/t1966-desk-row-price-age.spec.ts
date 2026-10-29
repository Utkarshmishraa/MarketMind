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
  return page.locator('[data-testid="desk-row"][data-key="pos:p0"] [data-field="line2"]');
}

test('T-1966: a Tracker price older than five seconds reads last trade with its age', async ({page}) => {
  const price = await openPositionAtAge(page, 8);
  await expect(price).toContainText('last trade · 8 s old');
  await expect(price).toHaveAttribute('data-price-word', 'last trade · 8 s old');
  await expect(price).not.toContainText(/\blive\b/);
});

test('T-1966: a Tracker price within five seconds can still read live', async ({page}) => {
  const price = await openPositionAtAge(page, 4);
  await expect(price).toHaveAttribute('data-price-word', 'live');
});
