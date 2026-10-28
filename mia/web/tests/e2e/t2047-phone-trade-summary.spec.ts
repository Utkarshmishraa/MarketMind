import {test, expect} from './support/test';
import {NOW, POSITIONS, closedLeg, mockTrades} from './support/trades-fixtures';
import {ALERTS_VIEW} from './support/shell-fixtures';

const trade = {...closedLeg(47), tradingsymbol: 'HDFCBANK26NOV680PE', display_name: 'HDFCBANK NOV 680 PE (SIMULATED)',
  r_net: -0.05, net_since_entry: -87, entry_price: 13, exit_price: 13};
const alerts = {...ALERTS_VIEW, alerts: [{event_id: 'simulated-hdfc-stop', category: 'PERSONAL_TRADE',
  name: trade.tradingsymbol, tradingsymbol: trade.tradingsymbol, event_type: 'STOP_HIT', tier: 'critical', event_at: NOW.toISOString()}]};

for (const [width, height] of [[384, 723], [411, 743], [698, 616]]) {
  test.describe(`T-2047 ${width}px touch phone`, () => {
    test.use({viewport: {width, height}, hasTouch: true, isMobile: true});
    test('trade risk, time and alert contract remain readable after scrolling', async ({page}) => {
      await page.clock.setFixedTime(NOW);
      await mockTrades(page, {positions: {...POSITIONS, items: [trade]}, trades: {items: [trade]}, alerts});
      await page.goto('/personal-trades?tab=history');
      const row = page.getByTestId('trade-row');
      await expect(row).toContainText('−0.05 trade R net');
      await row.scrollIntoViewIfNeeded();
      const clipped = await row.locator(':scope > span').evaluateAll(els => els.filter(el =>
        el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1).map(el => el.textContent));
      expect(clipped, 'every trade summary field fits its text box').toEqual([]);
      await row.click();
      await page.locator('[data-card="now"] .ui-card-title').click();
      const drawer = page.locator('.ui-drawer[data-open="true"]');
      await expect(drawer).toContainText('trade R');
      await expect(drawer).toContainText('13.00');
      await page.keyboard.press('Escape');

      await page.goto('/personal-trades');
      const alert = page.getByTestId('pt-alert');
      await expect(alert).toContainText('HDFCBANK NOV 680 PE');
      await expect(alert).not.toContainText(trade.tradingsymbol);
      await alert.scrollIntoViewIfNeeded();
      expect(await alert.locator('strong').evaluate(el => el.scrollWidth <= el.clientWidth + 1), 'alert contract fits').toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'no document horizontal scroll').toBe(true);
    });
  });
}
