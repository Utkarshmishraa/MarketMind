import {test, expect} from './support/test';
import {mockInsightContext} from './support/config-context';
import * as F from '../market-insight-fixtures.js';

// T-1394 port: the Options page's Spot card moved to the shell's Market & status panel (spec 6.4: the spot price is not on
// this page). Kept: the index row's age comes from that index's own quote timestamp, not an unstamped envelope; the
// envelope here carries no observed_at, so only the row stamp can give "8 s". The page itself shows no spot card.
test('Options spot uses the selected index quote timestamp, not an unstamped envelope', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsightContext(page, F.CONTEXT_CONFIG, {shell: 'fixture'});   // the old shell context was the real route
  await page.route('**/api/market-insight/market/session*', route => route.fulfill({json: F.OPEN}));
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill({json: {
    ...F.INDICES, indices: F.INDICES.indices.map(row => ({...row, timestamp: new Date(F.NOW - 8000).toISOString()})),
  }}));
  await page.goto('/market-insight');
  const nifty = page.getByTestId('market-panel').locator('tr[data-index="NIFTY 50"]');
  await expect(nifty).toContainText('25,010.50');
  await expect(nifty.locator('td').last()).toHaveText('8 s');
  await expect(page.locator('[data-card="spot"]')).toHaveCount(0);
  await expect(page.getByTestId('market-insight-screen')).not.toContainText('25,010.5');
});

for (const stamped of [true, false]) {
  test(`holding price ${stamped ? 'shows its source age' : 'distinguishes snapshot-read age from unknown quote time'}`, async ({page}) => {
    const now = Date.parse('2026-10-22T06:32:00Z');
    await page.clock.setFixedTime(new Date(now));
    await page.route('**/broker/kite/status', route => route.fulfill({json: {connected: true}}));
    await page.route('**/zerodha/holdings/manual', route => route.fulfill({json: {rows: [], count: 0, rupees: true}}));
    await page.route('**/zerodha/holdings?*', route => route.fulfill({json: [
      {symbol: 'SHIPWAVES', quantity: 10, avgPrice: 20, ltp: 21, pnl: 10,
        ...(stamped ? {priceAt: new Date(now - 8000).toISOString()} : {})},
    ], headers: {'X-Holdings-Synced-At': new Date(now - 12000).toISOString()}}));
    await page.goto('/portfolio');
    const row = page.getByTestId('kite-holding-tile').filter({hasText: 'SHIPWAVES'});
    await expect(row.getByTestId('quote-age')).toHaveText(stamped ? '8 s old' : 'Quote time unavailable · snapshot read 12 s ago');
  });
}
