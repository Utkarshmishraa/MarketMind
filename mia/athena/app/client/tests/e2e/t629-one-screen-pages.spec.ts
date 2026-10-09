import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

async function mockReadOnlyBackends(page: import('@playwright/test').Page) {
  const app = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app.origin && (['/session', '/settings', '/ux-designs', '/system'].includes(url.pathname) || url.pathname.startsWith('/_next/') || url.pathname === '/favicon.ico')) {
      return route.continue();
    }
    if (url.pathname.endsWith('/system/links')) {
      const groups = ['Trading services', 'Market data', 'AI services', 'Operations'];
      const items = Array.from({length: 21}, (_, index) => ({name: `Service ${String(index + 1).padStart(2, '0')}`,
        group: groups[Math.floor(index / 6)], status: index % 4 === 0 ? 'DEGRADED' : 'UP', ms: 18 + index,
        description: `Fixture health detail for service ${index + 1}.`, url: 'http://127.0.0.1:8000/health'}));
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items})});
    }
    if (url.origin === app.origin && url.pathname === '/api/ux-designs') {
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({designs: [
        {id: 'fixture-one', page: 'Dashboard', ticket: 'T-552', version: 2, title: 'One-screen overview', lead_status: 'DRAFT', notes: 'Keep the primary signal in view.', effective: {since: '2026-10-08T06:11:00Z'}},
        {id: 'fixture-two', page: 'Portfolio', ticket: 'T-595', version: 1, title: 'Portfolio review', lead_status: 'IN_REVIEW', notes: 'Fixture card for overflow measurement.', effective: {since: '2026-10-08T06:11:00Z'}},
        {id: 'fixture-three', page: 'Market insight', ticket: 'T-608', version: 2, title: 'Context and chain', lead_status: 'DRAFT', notes: 'Fixture card for overflow measurement.', effective: {since: '2026-10-08T06:11:00Z'}},
      ], problems: []})});
    }
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'})});
  });
}

test('T-629 Settings keeps Kite status and section controls on one screen at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/settings?settings=v2');
  const root = page.locator('[data-viewer]');
  await expect(root).toBeVisible();
  await expect(root.getByRole('navigation', {name: 'Settings sections'})).toBeVisible();
  await expect(root.getByRole('heading', {name: 'Zerodha Kite'})).toBeVisible();
  const bounds = await page.evaluate(() => {
    const root = document.querySelector('[data-viewer]') as HTMLElement;
    const box = root.getBoundingClientRect();
    return {documentHeight: document.documentElement.scrollHeight, viewportHeight: innerHeight,
      bottom: box.bottom, scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'Settings has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'Settings root fits below the shell').toBeLessThanOrEqual(769);
  expect(bounds.scrollHeight, 'Settings root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
  await expect(page).toHaveScreenshot('settings-v2-one-screen-1366x768.png', {fullPage: false});
  await info.attach('settings-v2-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

test('T-629 UX designs keeps the review status visible on one screen at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/ux-designs');
  const root = page.locator('[data-ux-designs], div[class*="UxDesigns_page"]');
  await expect(root).toBeVisible();
  await expect(root.getByRole('heading', {name: 'UX designs'})).toBeVisible();
  await expect(root.getByRole('heading', {name: 'One-screen overview'})).toBeVisible();
  const bounds = await page.evaluate(() => {
    const root = document.querySelector('[data-ux-designs], div[class*="UxDesigns_page"]') as HTMLElement;
    const box = root.getBoundingClientRect();
    return {documentHeight: document.documentElement.scrollHeight, bottom: box.bottom,
      scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'UX designs has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'UX designs root fits below the shell').toBeLessThanOrEqual(769);
  expect(bounds.scrollHeight, 'UX designs root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
  await expect(page).toHaveScreenshot('ux-designs-one-screen-1366x768.png', {fullPage: false});
  await info.attach('ux-designs-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

test('T-629 System keeps service health visible on one screen at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/system');
  const root = page.getByRole('heading', {name: 'System'}).locator('xpath=ancestor::main[1]');
  await expect(root).toBeVisible();
  await expect(root.getByRole('heading', {name: 'System'})).toBeVisible();
  await expect(root.getByText('15/21 reachable')).toBeVisible();
  await expect(root.getByRole('link', {name: /Service 21/})).toBeVisible();
  const bounds = await page.evaluate(() => {
    const title = Array.from(document.querySelectorAll('h1')).find(item => item.textContent?.trim() === 'System');
    const root = title?.closest('main') as HTMLElement;
    const box = root.getBoundingClientRect();
    return {documentHeight: document.documentElement.scrollHeight, bottom: box.bottom,
      scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'System has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'System root fits below the shell').toBeLessThanOrEqual(769);
  expect(bounds.scrollHeight, 'System root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
  await expect(page).toHaveScreenshot('system-links-one-screen-1366x768.png', {fullPage: false});
  await info.attach('system-links-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

for (const [width, height] of [[1366, 768], [1536, 730], [1673, 908]] as const) {
  test(`T-629 Session keeps readiness visible on one screen at ${width}x${height}${width === 1366 ? ' @visual' : ''}`, async ({page}, info) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await mockReadOnlyBackends(page);
    await page.goto('/session?session=v2');
    const root = page.locator('[data-session-v2]');
    await expect(root).toBeVisible();
    await expect(root.getByRole('heading', {name: 'Session and checks'})).toBeVisible();
    await expect(root.locator('[data-readiness]')).toBeVisible();
    const bounds = await page.evaluate(() => {
      const root = document.querySelector('[data-session-v2]') as HTMLElement;
      const box = root.getBoundingClientRect();
      return {documentHeight: document.documentElement.scrollHeight, viewportHeight: innerHeight,
        top: box.top, bottom: box.bottom, scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
    });
    expect(bounds.documentHeight, 'Session has no page-level scroll').toBeLessThanOrEqual(height + 1);
    expect(bounds.top).toBeGreaterThanOrEqual(0);
    expect(bounds.bottom, 'Session root fits below the shell').toBeLessThanOrEqual(height + 1);
    expect(bounds.scrollHeight, 'Session root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
    if (width === 1366) {
      await expect(page).toHaveScreenshot('session-v2-one-screen-1366x768.png', {fullPage: false});
      await info.attach('session-v2-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
    }
  });
}
