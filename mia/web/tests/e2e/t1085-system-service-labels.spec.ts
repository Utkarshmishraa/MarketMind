import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

const NOW = new Date('2026-10-22T08:30:00+05:30');
const HEALTH = {
  platform: 'degraded', required: ['orchestrator', 'server', 'tracker'], optional: ['insight'],
  orchestrator: 'healthy', server: 'healthy', tracker: 'healthy', zerodha: 'expired',
  zerodha_detail: 'SIMULATED: Kite access token expired at 06:00 IST',
  insight: 'degraded', insight_detail: 'SIMULATED: Kite token state EXPIRED',
};

test('T-1085 System names each service and explains pre-open degraded states from the health response', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill({json: {tokenValid: false, tokenUnverified: true}});
    if (url.pathname.endsWith('/health')) return route.fulfill({json: HEALTH});
    if (url.pathname.endsWith('/session/today')) return route.fulfill({json: {checked_at: '2026-10-22T08:29:00+05:30', checks: [
      {name: 'Services', status: 'FAIL', detail: 'platform degraded, orchestrator healthy, server healthy, insight degraded, tracker healthy'},
      {name: 'Trading mode SHADOW', status: 'PASS', detail: 'Mode SHADOW'},
      {name: 'Session recorder', status: 'PASS', detail: 'Last write 1 s ago'},
      {name: 'AI analysis (AIAD)', status: 'PASS', detail: 'Available'},
    ]}});
    if (url.pathname.endsWith('/system/links')) return route.fulfill({json: {items: [
      {name: 'server', status: 'UP'}, {name: 'insight', status: 'DEGRADED'}, {name: 'decisions', status: 'UP'},
      {name: 'trades', status: 'UP'}, {name: 'ai', status: 'UP'},
    ], observed_at: '2026-10-22T02:59:00Z'}});
    return route.fulfill({json: {status: 'UNKNOWN', items: [], jobs: [], settings: [], entries: [], loads: [], symbols: {}, state: 'UNKNOWN'}});
  });
  await page.goto('/system?view=checks');
  const check = page.locator('[data-check="services"]');
  await expect(check).toContainText('MarketMind platform degraded');
  await expect(check).toContainText('Decisions healthy');
  await expect(check).toContainText('MarketMind server healthy');
  await expect(check).toContainText('Insight data degraded');
  await expect(check).toContainText('Trades healthy');
  await expect(check).toContainText('Kite session: SIMULATED: Kite access token expired at 06:00 IST');
  await expect(check).toContainText('Insight data: SIMULATED: Kite token state EXPIRED');
  await expect(check).not.toContainText(/(?:^|[· ])(?:orchestrator|tracker)\s+(?:healthy|degraded)\b/);
  await expect(check).toHaveScreenshot('t1085-service-labels-and-reasons.png');
  await page.goto('/system');
  const services = page.locator('[data-system-section="services"]');
  const serviceList = services.locator('[class*="serviceList"]');
  for (const name of ['MarketMind server', 'Insight data', 'Decisions', 'Trades', 'AI']) await expect(serviceList.getByText(name, {exact: true})).toBeVisible();
  await expect(serviceList).not.toContainText(/\b(server|insight|decisions|trades|ai)\b/);
  await expect(services).toHaveScreenshot('t1085-system-service-names.png');
});
