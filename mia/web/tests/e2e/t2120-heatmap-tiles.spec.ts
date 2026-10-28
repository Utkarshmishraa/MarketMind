import {expect, test, type Page} from './support/test';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

// T-2120 (owner 28 Oct: "heatmap tiles too small to read, especially on phones"; live check 29 Oct: tiles 28 px tall on a
// phone): every tile shows its symbol and % change at 12 px or more with nothing cut, a phone tile is a 44 px touch target
// with fewer tiles per row, and a tap opens the company details. Layout values: mia/config/ui/layout.json
// dashboardHeat.tile. SIMULATED backends, fixed clock, behaviour only. Fails on the old code (28 px phone tiles; tiles not
// tappable on a phone).

async function openDashboard(page: Page, width: number, height: number) {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.setViewportSize({width, height});
  await page.goto('/dashboard');
  await expect(page.locator('[data-testid="heatmap"] button').first()).toBeVisible({timeout: 40_000});
}

async function tiles(page: Page) {
  return page.locator('[data-testid="heatmap"] button').evaluateAll(els => els.map(el => {
    const b = el.getBoundingClientRect();
    const parts = [...el.querySelectorAll<HTMLElement>('span')].filter(s => s.textContent?.trim());
    return {name: el.getAttribute('aria-label') || '', w: b.width, h: b.height, visible: b.width > 0 && b.height > 0,
      cut: el.scrollHeight > el.clientHeight + 1 || parts.some(s => s.scrollWidth > s.clientWidth + 1),
      minFont: Math.min(...parts.map(s => parseFloat(getComputedStyle(s).fontSize))), texts: parts.map(s => s.textContent!.trim())};
  }).filter(t => t.visible));
}

for (const [w, h, phone] of [[384, 800, true], [1366, 768, false]] as const) {
  test.describe(`${w}x${h}`, () => {
    if (phone) test.use({hasTouch: true, isMobile: true});
    test(`T-2120 heatmap at ${w}x${h}: symbol and % change readable, nothing cut${phone ? ', 44 px tiles, tap opens details' : ''}`, async ({page}) => {
      await openDashboard(page, w, h);
      const list = await tiles(page);
      expect(list.length, 'tiles drawn').toBeGreaterThan(3);
      for (const t of list) {
        expect(t.texts.length, `${t.name}: symbol and value`).toBe(2);
        expect(t.texts[1], `${t.name}: shows its % change`).toMatch(/%|loading|no quote/);
        expect(t.minFont, `${t.name}: text >= 12 px`).toBeGreaterThanOrEqual(12);
        expect(t.cut, `${t.name}: nothing clipped (${t.texts.join(' ')})`).toBe(false);
        expect(t.w, `${t.name}: tile width`).toBeGreaterThanOrEqual(44);
        if (phone) expect(t.h, `${t.name}: phone tile height`).toBeGreaterThanOrEqual(44);
      }
      if (phone) {
        // fewer tiles per row: no row holds more than two tiles across a phone card
        const rows = new Map<number, number>();
        for (const t of await page.locator('[data-testid="heatmap"] button').evaluateAll(els => els.map(e => Math.round(e.getBoundingClientRect().top))))
          rows.set(t, (rows.get(t) || 0) + 1);
        expect(Math.max(...rows.values()), 'at most two tiles per row on a phone').toBeLessThanOrEqual(2);
        await page.locator('[data-testid="heatmap"] button[aria-label*="Open research"]').first().tap();
        await expect(page.getByRole('dialog').getByRole('button', {name: 'Close · Esc'})).toBeVisible();
      }
    });
  });
}
