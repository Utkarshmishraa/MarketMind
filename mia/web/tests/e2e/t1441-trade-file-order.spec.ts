import {test, expect} from './support/test';
import {NOW, mockTrades} from './support/trades-fixtures';

// T-1441 (owner 23 Oct): on the selected trade's cards the "Targets & stop" card comes first, top of the first column,
// then Now, At the stop, Your plan and GTT, Fills and orders, Events, How the money is counted. Order only (heights
// belong to the shared card layout). Fixture data, fixed clock. Fails on the old order (Now first, Targets third).
const ORDER = ['targets', 'now', 'stop', 'plan', 'trade', 'events', 'basis'];

for (const [w, h] of [[1366, 768], [1920, 1080]]) {
  test(`T-1441 open trade at ${w}x${h}: Targets & stop is the first card of the first column and the order follows the list`, async ({page}) => {
    await mockTrades(page);
    await page.clock.setFixedTime(NOW);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/personal-trades');
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
    await page.getByTestId('lane-open').getByTestId('trade-row').filter({hasText: 'KALYANKJIL'}).click();
    const cards = await page.locator('.ui-grid > .ui-card').evaluateAll(els => els.map(e => {
      const r = e.getBoundingClientRect();
      return {id: e.getAttribute('data-card'), x: Math.round(r.left), y: Math.round(r.top), title: e.querySelector('.ui-card-title')?.textContent || ''};
    }));
    expect(cards.map(c => c.id)).toEqual(ORDER);
    const first = cards[0];
    expect(first.title).toContain('Targets & stop');
    expect(first.x, 'first column').toBe(Math.min(...cards.map(c => c.x)));
    expect(first.y, 'top of the grid').toBe(Math.min(...cards.map(c => c.y)));
    // the rule stop is part of the first card, and "Now" no longer comes before it
    await expect(page.locator('[data-card="targets"]').getByTestId('levels-lead')).toContainText('Stop in force');   // T-2050: the one stop in force
  });
}
