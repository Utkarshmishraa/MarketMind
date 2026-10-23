import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const FIXED_NOW = new Date('2026-10-19T07:30:00+05:30');

async function mockSystem(page: Page) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill({json: {connected: true, hasApiKey: true, hasAccessToken: true}});
    if (url.pathname.endsWith('/system/links')) return route.fulfill({json: {items: [{name: 'Orchestrator', status: 'UP', ms: 12}], observed_at: '2026-10-19T01:59:00Z'}});
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill({json: {observed_at: '2026-10-19T01:59:00Z', alerts: [], jobs: []}});
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) return route.fulfill({json: {settings: []}});
    return route.fulfill({json: {mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}});
  });
}

test('T-1080 Accounts and imports leaves Kite expiry and setup on the Kite tab', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page);
  await page.goto('/system?view=accounts');

  const accounts = page.locator('main[data-system-view="accounts"]');
  await expect(accounts).toBeVisible();
  await expect(accounts).not.toContainText('Zerodha API Connection');
  await expect(accounts).not.toContainText('midnight IST');
  await expect(accounts).not.toContainText('Quick Reconnect');

  // T-1403: the System tabs are in the header; "Kite" is the Kite, rules and data view
  await expect(page.locator('[data-shell="app"]:not([data-local="unknown"])')).toBeAttached({timeout: 30_000});
  await page.getByTestId('page-tabs').getByRole('link', {name: 'Kite', exact: true}).click();
  const settingsTabs = page.getByRole('navigation', {name: 'Settings sections'});
  // a click that lands before the new view hydrates is dropped (gate under load, 20 Oct): click until the section is selected
  const kiteSection = settingsTabs.getByRole('button', {name: /Kite/});
  await expect(async () => {
    await kiteSection.click();
    await expect(kiteSection).toHaveAttribute('aria-current', 'true', {timeout: 1000});
  }).toPass();
  const kiteContent = page.locator('[data-viewer="owner"] main');
  await expect(kiteContent).toContainText('Session expiry: 06:00 IST the next day');
  await expect(kiteContent).not.toContainText('midnight IST');
});
