import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

async function mockReadOnlyBackends(page: import('@playwright/test').Page) {
  const app = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app.origin && (url.pathname === '/session' || url.pathname.startsWith('/_next/') || url.pathname === '/favicon.ico')) {
      return route.continue();
    }
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'})});
  });
}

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
