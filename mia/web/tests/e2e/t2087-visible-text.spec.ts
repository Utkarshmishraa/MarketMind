import {test, expect} from './support/test';
import {mockShell, openAlerts} from './support/shell-fixtures';
const now = new Date('2026-10-27T11:05:00+05:30');
const alert = {event_id: 'oct27-critical', alert_key: 'oct27-critical', event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE',
  position_id: 'oct27-position', tradingsymbol: 'STOCKX26NOV2500CE', name: 'STOCKX NOV 2500 CE (SIMULATED)', event_at: '2026-10-27T11:04:55+05:30'};
for (const [width, height] of [[384, 800], [1197, 900], [1366, 768], [1920, 1080]]) {
  test.describe(`${width}x${height}`, () => {
    test.use({viewport: {width, height}, hasTouch: width === 384, isMobile: width === 384});
    test('T-2087 visible page name and critical alert text fit, accessible duplicates stay available', async ({page}) => {
      await page.clock.setFixedTime(now);
      await mockShell(page, {alerts: {view: 'alerts', alerts: [alert], active: [{position_id: alert.position_id, key: alert.position_id,
        tradingsymbol: alert.tradingsymbol, current_stop: 78.95, ltp: 78.9}], queue: {items: []}}});
      await page.goto('/orchestrator');
      const title = page.getByRole('navigation', {name: 'Pages', exact: true}).getByRole('link', {name: 'Desk', exact: true});
      await title.scrollIntoViewIfNeeded();
      await expect(title).toBeInViewport();
      expect(await title.evaluate(n => n.scrollWidth <= n.clientWidth && n.scrollHeight <= n.clientHeight)).toBe(true);
      await expect(page.locator('h1')).toHaveText('Desk');
      await expect(page.getByTestId('global-alert-announcer')).toHaveAttribute('aria-live', 'assertive');
      await openAlerts(page);   // T-2116: the alerts rail is closed on load on every width; the header's alert icon opens it
      const item = page.getByTestId('alert-box').locator('[data-alert="oct27-critical"]');
      await expect(item).toBeVisible();
      await item.scrollIntoViewIfNeeded();
      await expect(item).toContainText('Stop level reached');
      const clipped = await item.evaluate(root => [...root.querySelectorAll<HTMLElement>('*')].filter(n => {
        const s = getComputedStyle(n);
        return (s.overflowX === 'hidden' && n.scrollWidth > n.clientWidth) || (s.overflowY === 'hidden' && n.scrollHeight > n.clientHeight);
      }).map(n => n.textContent));
      expect(clipped).toEqual([]);
    });
  });
}
