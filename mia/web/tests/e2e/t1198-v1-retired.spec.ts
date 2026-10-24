import {test, expect, type Page} from './support/test';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH} from './support/config-context';
import {BASE_URL} from './support/env';

// T-1198 (owner 21 Oct, "one purpose one component"): the v1 shell, Trades, Session and Settings pages are retired.
// The old URLs keep working, and an old ?shell=v1 / ?pt=v1 / ?session=v1 / ?settings=v1 link or a remembered v1 choice
// (localStorage mia.shell / mia.pt / mia.session / mia.settings) renders the page.
// Old behaviour this fails on: ?shell=v1 rendered the v1 top bar (header.topbar + HeaderStatus strip, no data-shell="app"),
// ?pt=v1 rendered the v1 Personal trades page (no main[data-testid="pt-page"]), and System › Accounts mounted the legacy
// Settings page (section tabs, no data-testid="system-accounts").
// Fully mocked backends (SIMULATED fixture bodies), fixed clock.

const NOW = new Date('2026-10-08T11:41:58+05:30');
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

function fixture(pathname: string): unknown {
  if (pathname.endsWith('/api/tracker/personal/positions')) return {items: [], day: {}, sync: {market: 'CLOSED'}};
  if (pathname.endsWith('/api/tracker/personal/trades')) return {items: [], totals: null};
  if (pathname.endsWith('/api/tracker/personal/prices')) return {items: [], quote: {state: 'SIMULATED'}};
  if (pathname.endsWith('/api/broker/accounts')) return [];
  if (pathname.endsWith('/api/settings') || pathname.endsWith('/mia-backend/server/settings')) return {settings: [{key: 'mode', value: 'SIMULATED'}]};   // the client reroutes /api/settings to the server proxy
  // T-1208: no config (the old shell context body carried none); the machine route's read-only flag
  if (pathname.endsWith(CONFIG_CONTEXT_PATH)) return {};
  if (pathname === SHELL_MACHINE_PATH) return {readOnly: false};
  return {items: [], checks: [], jobs: [], alerts: [], indices: [], settings: [], status: 'SIMULATED', mode: 'SIMULATED'};
}

async function mockBackends(page: Page, remembered: 'v1' | null = null) {
  await page.clock.setFixedTime(NOW);
  if (remembered) {
    await page.addInitScript(value => {
      try { for (const key of ['mia.shell', 'mia.pt', 'mia.session', 'mia.settings']) localStorage.setItem(key, value); } catch { /* fixture only */ }
    }, remembered);
  }
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', route => {
    const request = route.request(), url = new URL(request.url());
    const backend = url.origin !== appOrigin || url.pathname.startsWith('/mia-backend/') || url.pathname.startsWith('/api/');
    if (!backend) return route.fallback();
    if (request.method() !== 'GET') return route.abort();
    return route.fulfill(json(fixture(url.pathname)));
  });
}

async function expectAppShell(page: Page) {
  await expect(page.locator('[data-shell="app"]')).toBeVisible({timeout: 30_000});
  await expect(page.locator('header.topbar')).toHaveCount(0);           // the v1 top bar
  await expect(page.locator('.statusbar')).toHaveCount(0);              // the v1 HeaderStatus strip
  await expect(page.getByText(/Try the new (Personal trades|Session and checks|Settings) layout/)).toHaveCount(0);
}

for (const remembered of [null, 'v1'] as const) {
  const how = remembered ? 'a remembered v1 choice' : 'a v1 link';
  test(`T-1198 ?shell=v1 renders the one v2 shell (${how})`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await mockBackends(page, remembered);
    await page.goto('/news?shell=v1');
    await expectAppShell(page);
  });

  test(`T-1198 ?pt=v1 renders Personal trades v2 (${how})`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await mockBackends(page, remembered);
    await page.goto('/personal-trades?pt=v1');
    await expect(page.locator('main[data-testid="pt-page"]')).toBeVisible({timeout: 30_000});
    await expectAppShell(page);
  });

  test(`T-1198 ?session=v1 opens System with Session and checks v2 (${how})`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await mockBackends(page, remembered);
    await page.goto('/session?session=v1');
    await expect(page).toHaveURL(/\/system(\?|$)/);
    await expect(page.locator('main[data-system-page]')).toBeVisible({timeout: 30_000});
    await page.goto('/system?view=checks&session=v1');
    await expect(page.locator('main[data-session-page]')).toBeVisible({timeout: 30_000});
    await expectAppShell(page);
  });

  test(`T-1198 ?settings=v1 opens System; Accounts is the v2 view (${how})`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await mockBackends(page, remembered);
    await page.goto('/settings?settings=v1');
    await expect(page).toHaveURL(/\/system(\?|$)/);
    await expect(page.locator('main[data-system-page]')).toBeVisible({timeout: 30_000});
    await page.goto('/system?view=accounts&settings=v1');
    const accounts = page.getByTestId('system-accounts');
    await expect(accounts).toBeVisible({timeout: 30_000});
    // the sections moved from the legacy page, all in one column (no legacy section tabs, no source switch)
    await expect(accounts.getByText('Broker Connections', {exact: false}).first()).toBeVisible();
    await expect(accounts.getByText('Manual Holdings Import', {exact: false}).first()).toBeVisible();
    await expect(accounts.getByText('Mutual Funds in Portfolio Analysis', {exact: false}).first()).toBeVisible();
    await expect(accounts.getByText('System Status', {exact: true})).toBeVisible();
    await expect(page.locator('.section-tabs')).toHaveCount(0);
    await expect(page.getByText('Market data sources', {exact: false})).toHaveCount(0);
    await expectAppShell(page);
  });
}
