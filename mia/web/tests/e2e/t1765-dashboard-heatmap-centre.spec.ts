import {test, expect, type Page} from './support/test';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {TOLERANCE_PX, boxOf, expectAtMostFraction, expectInside, expectNoOverlap, viewport} from './support/layout-relations';

// T-1765 (owner 24 Oct: "i want the heatmap to be visible in the center currently its too low and feels like hiding
// below... keep in center and other cards can be moved around to provide the space required"). Root cause: the heatmap
// was the last card in the Dashboard's reading order and the template packs cards first fit, so it got whatever was left:
// at 1366x768 and 1536x730 (three columns) nothing, it was listed under "More"; at 1673x908 (four columns) one row at the
// bottom with its map cut. Now it is the second card (after the act-now one) at the size layout.json dashboardHeat gives
// for the drawn column count, so it starts at the top of the middle columns and the whole map shows on the first screen.
// SIMULATED backends, fixed clock, relations only (no pixels, no screenshots). Fails on the old layout.
const DESKTOP = [[1366, 768], [1536, 730], [1673, 908]] as const;

async function openDashboard(page: Page, width: number, height: number) {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.setViewportSize({width, height});
  await page.goto('/dashboard');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await expect(page.locator('[data-testid="heatmap"] button').first()).toBeVisible({timeout: 40_000});
}

for (const [w, h] of DESKTOP) {
  test(`T-1765 Dashboard at ${w}x${h}: the heatmap is in the middle at the top and wholly on the first screen`, async ({page}) => {
    await openDashboard(page, w, h);
    const grid = page.locator('.ui-grid');
    const heat = page.locator('[data-card="heat"]');
    const cols = Number(await grid.getAttribute('data-grid-cols'));
    expect(cols, 'a desktop grid of three or more columns').toBeGreaterThanOrEqual(3);
    const g = await boxOf(grid, 'card grid');
    const hb = await boxOf(heat, 'heatmap card');
    // FUNCTIONAL: in the middle: it covers the grid's centre line, with a column of cards beside it, and is not a band
    expect(hb.x < g.x + g.width / 2 && hb.x + hb.width > g.x + g.width / 2, 'the heatmap covers the middle of the grid').toBe(true);
    await expectAtMostFraction(heat, grid, (cols - 1) / cols, 'the heatmap leaves a side column (R-108)');
    const others = page.locator('.ui-grid > .ui-card:not([data-card="heat"])');
    const boxes = await Promise.all((await others.all()).map((c, i) => boxOf(c, `card ${i}`)));
    expect(boxes.some(b => b.x + b.width <= hb.x + TOLERANCE_PX), 'cards stand in a column left of the heatmap').toBe(true);
    // at the top: it starts on the grid's first row
    expect(Math.abs(hb.y - g.y) <= TOLERANCE_PX, `the heatmap starts on the first row (${Math.round(hb.y)} vs ${Math.round(g.y)})`).toBe(true);
    // UX: the whole card and the whole map are on the first screen; nothing of the map is cut behind "Show details"
    await expectInside(heat, viewport(page), 'the heatmap card is on the first screen');
    await expectInside(page.getByTestId('heatmap'), heat.locator('.ui-card-body'), 'the map is whole inside its card');
    await expect(heat).not.toHaveAttribute('data-clipped', /.*/);
    expect(await page.evaluate(() => document.scrollingElement!.scrollHeight <= window.innerHeight + 1), 'the page does not scroll').toBe(true);
    // the act-now card (ideas waiting on the Desk) stays on the first screen, ahead of the heatmap
    await expectInside(page.locator('[data-card="approve"]'), viewport(page), 'To approve is on the first screen');
    // nothing overlaps
    const all = [hb, ...boxes];
    for (let i = 0; i < all.length; i++) for (let j = i + 1; j < all.length; j++) await expectNoOverlap(all[i], all[j], `cards ${i} and ${j}`);
  });
}

test('T-1765 Dashboard at 390 px: no sideways scroll and the heatmap is near the top of the stacked cards', async ({page}) => {
  await openDashboard(page, 390, 844);
  expect(await page.evaluate(() => document.scrollingElement!.scrollWidth <= window.innerWidth), 'no sideways scroll').toBe(true);
  const order = await page.locator('.ui-grid > .ui-card').evaluateAll(els => els.map(e => (e as HTMLElement).dataset.card));
  expect(order.indexOf('heat'), `the heatmap is one of the first two cards (${order.join(', ')})`).toBeGreaterThanOrEqual(0);
  expect(order.indexOf('heat')).toBeLessThanOrEqual(1);
  await expectInside(page.locator('[data-card="heat"]'), page.locator('.ui-grid'), 'the heatmap fits the phone width', 'x');
});
