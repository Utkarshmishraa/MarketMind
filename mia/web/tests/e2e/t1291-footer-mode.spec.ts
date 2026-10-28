import {test, expect, type Page} from './support/test';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH} from './support/config-context';

// T-1291 (regression from T-1266): the shell footer said "mode UNAVAILABLE" on every page except System. T-2122 (owner
// 28 Oct 2026): the SHADOW / PAPER / ALERT trading mode is deleted, so the slot is the fixed fact "No orders" on every
// page, read from nothing: the readiness read below still carries an old-style mode row and the chip ignores it.
// Fails on the old code (it showed "SHADOW"). Every backend body is SIMULATED; the clock is fixed.
const NOW = '2026-10-22T11:00:00+05:30';

async function mock(page: Page, reads: string[]) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(NOW));
  await page.route('**/*', route => {
    const p = new URL(route.request().url()).pathname;
    if (!p.startsWith('/api/') && !p.startsWith('/mia-backend/')) return route.continue();
    if (p === SHELL_MACHINE_PATH) return route.continue();
    if (p.endsWith(CONFIG_CONTEXT_PATH)) return route.fallback();
    reads.push(p);
    if (p.endsWith('/session/today')) return route.fulfill({json: {checked_at: '2026-10-22T10:59:30+05:30', checks: [
      {name: 'Zerodha session', status: 'PASS', detail: 'SIMULATED: valid for today'},
      {name: 'Trading mode SHADOW', status: 'PASS', detail: 'Mode SHADOW'},
    ]}});
    if (p.endsWith('/session/mode')) return route.fulfill({json: {mode: 'LIVE', session: 'ACTIVE', trading_day: true, calendar_verified: true}});
    if (p.endsWith('/kite/status')) return route.fulfill({json: {connected: true, hasCredentials: true}});
    return route.fulfill({status: 503, json: {detail: 'SIMULATED: endpoint not used by this test'}});
  });
}

test('T-1291 / T-2122 the Market panel on the Dashboard says No orders and never shows a trading mode', async ({page}) => {
  const reads: string[] = [];
  await mock(page, reads);
  await page.goto('/dashboard');
  const mode = page.locator('[data-testid="market-panel"] [data-chip="mode"]');
  await expect(mode).toHaveText('No orders');
  await expect(mode).toHaveAttribute('title', 'Decision support only: MarketMind never places orders.');
  await expect(page.locator('[data-testid="market-panel"]')).not.toContainText('SHADOW');
  expect(reads.some(p => p.endsWith('/settings-overview')), 'T-1266: settings-overview stays off the Dashboard').toBe(false);
});
