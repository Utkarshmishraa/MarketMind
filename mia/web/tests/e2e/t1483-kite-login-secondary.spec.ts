import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

// T-1483 (design review 23 Oct #10): while Kite was CONNECTED, "Log in again" was the filled main button of the System
// page (Health's Kite card and the Kite tab's step 2). A login from the wrong machine logs the live machine out, so a
// healthy session must look calm: the login is a secondary (outlined) action while connected and the filled main action
// only when a login is needed (expired, ended, before the open). Mocked data, fixed clock.
const FIXED_NOW = new Date('2026-10-19T07:30:00+05:30');
const CONNECTED = {connected: true, hasApiKey: true, hasAccessToken: true};
const EXPIRED = {connected: false, hasApiKey: true, hasAccessToken: false, tokenExpired: true};

async function mockSystem(page: Page, kite: object) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill({json: kite});
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill({json: {observed_at: '2026-10-19T01:59:00Z', alerts: [], jobs: []}});
    return route.fulfill({json: {mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}});
  });
}

const background = (el: import('@playwright/test').Locator) => el.evaluate(node => getComputedStyle(node).backgroundColor);
const transparent = (c: string) => c === 'transparent' || /rgba\(\s*0,\s*0,\s*0,\s*0\s*\)/.test(c);

for (const [width, height] of [[1366, 768], [390, 844]] as const) {
  test(`T-1483 Health: 'Log in again' is a quiet secondary button while Kite is connected at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    await mockSystem(page, CONNECTED);
    await page.goto('/system');
    const card = page.locator('[data-kite-state="CONNECTED"]');
    const login = card.getByRole('link', {name: 'Log in again'});
    await expect(login).toBeVisible();
    await expect(login).toHaveAttribute('data-emphasis', 'secondary');
    expect(transparent(await background(login)), 'a connected session never shows a filled login button').toBe(true);
  });
}

test('T-1483 Health: the login is the filled main action when the session has expired', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page, EXPIRED);
  await page.goto('/system');
  const login = page.locator('[data-kite-state="BEFORE_OPEN"]').getByRole('link', {name: 'Open Kite login'});
  await expect(login).toBeVisible();
  await expect(login).toHaveAttribute('data-emphasis', 'primary');
  expect(transparent(await background(login)), 'an expired session asks for the login with a filled button').toBe(false);
});

test('T-1483 Kite tab: step 2 looks like the other secondary buttons while connected, filled when expired', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockSystem(page, CONNECTED);
  await page.goto('/system?view=settings');
  // a healthy session opens the tab on Rules; the Kite section is one click away
  await page.getByRole('navigation', {name: 'Settings sections'}).getByRole('button', {name: /Zerodha Kite/}).click();
  const quiet = await background(page.getByRole('button', {name: 'Run checks'}));
  const again = page.getByRole('link', {name: 'Log in again'});
  await expect(again).toBeVisible();
  expect(await background(again), 'connected: the login matches the secondary "Run checks" button').toBe(quiet);

  await page.unrouteAll({behavior: 'ignoreErrors'});
  await mockSystem(page, EXPIRED);
  await page.reload();
  const open = page.getByRole('link', {name: 'Open Kite login'});
  await expect(open).toBeVisible();
  expect(await background(open), 'expired: the login is the filled main action').not.toBe(await background(page.getByRole('button', {name: 'Run checks'})));
});
