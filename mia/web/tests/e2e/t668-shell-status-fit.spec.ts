import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

test('T-668 server HTML supplies the default density before hydration', async ({request}) => {
  const response = await request.get('/dashboard');
  expect(response.ok()).toBeTruthy();
  expect(await response.text()).toMatch(/<html[^>]*data-density="comfort"/);
});

for (const width of [1280, 1366, 1673]) {
  test(`T-668 shell status labels stay readable at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height: 768});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin === new URL(BASE_URL).origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.fallback();
      if (route.request().method() !== 'GET') return route.abort();
      return route.fulfill({status: 503, contentType: 'application/json', body: '{"detail":"SIMULATED unavailable provider"}'});
    });
    await page.goto('/dashboard');
    await expect(page.locator('[data-chip="phase"]')).toHaveAttribute('data-phase', 'UNVERIFIED');
    const clipped = await page.locator('[data-shell="app"] header [data-chip]').evaluateAll(chips => chips.flatMap(chip => {
      if (!chip.checkVisibility()) return [];
      const rect = chip.getBoundingClientRect();
      const parts = [...chip.children].filter(child => child.checkVisibility());
      return parts.some(child => {
        const part = child.getBoundingClientRect();
        return part.left < rect.left - 1 || part.right > rect.right + 1;
      }) ? [chip.getAttribute('data-chip')] : [];
    }));
    expect(clipped, 'warning words and source labels must not be clipped').toEqual([]);
  });
}
