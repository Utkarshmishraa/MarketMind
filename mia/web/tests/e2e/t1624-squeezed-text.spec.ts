import {test, expect, type Page} from './support/test';
import {NOW, mockTrades} from './support/trades-fixtures';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

// T-1624 (live sweep 23 Oct, left from T-1562): words cut to nothing. The right rail's data slot (about 60 px at 1366,
// fixed slots so nothing moves) read "Data: st…" for "Data: stream down". Now the slot's word fits it: "No feed" for a
// stopped Kite stream (a non-Kite source by its name, e.g. "REPLAY"); the full words are its tooltip and the "?" panel.
// SIMULATED shell and Dashboard reads, fixed clock. Fails on the old code: the slot's text is wider than the slot.
// The Trades head "BANK…" was fixed by T-1479 first (its spec t1479-trade-names-full covers the head).
// Also verifies the Dashboard heatmap title at 851 px is whole (T-1562's card title rule).
const fit = (page: Page, sel: string) => page.locator(sel).first().evaluate(el => ({text: (el.textContent || '').trim(),
  width: Math.round(el.getBoundingClientRect().width), need: el.scrollWidth, client: el.clientWidth}));

for (const [w, h] of [[1366, 768], [1280, 720]] as const) {
  test(`T-1624 rail at ${w}px: a stopped Kite stream reads "No feed", whole, with the full words in the tooltip`, async ({page}) => {
    await mockTrades(page);
    await page.route('**/api/shell/stream', r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({state: 'down', connected: false})}));
    await page.clock.setFixedTime(NOW);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/personal-trades');
    const data = page.locator('[data-testid="market-status"] [data-chip="data"]');
    await expect(data).toHaveText('No feed', {timeout: 40_000});
    await expect(data).toHaveAttribute('title', /Kite stream down/);
    const slot = await fit(page, '[data-testid="market-status"] [data-chip="data"]');
    expect(slot.need, `"${slot.text}" fits its slot (${slot.client} px)`).toBeLessThanOrEqual(slot.client + 1);
  });
}

test('T-1624 Dashboard at 851 px: the heatmap card title is whole (T-1562 card title rule)', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.setViewportSize({width: 851, height: 900});
  await page.goto('/dashboard');
  // T-1643: at 851 px the grid draws two readable columns (a card is never narrower than --card-min-w), so the heatmap,
  // eighth in the Dashboard's order, is in "More (n)" there; drawn or listed, its title is whole
  await expect(page.locator('[data-card="heat"] .ui-card-title, [data-card="more"] .ui-card-more-list').first()).toContainText('heatmap', {timeout: 40_000});
  if (await page.locator('[data-card="heat"]').count()) {
    const t = await fit(page, '[data-card="heat"] .ui-card-title');
    expect(t.client, `"${t.text}" is drawn whole`).toBeGreaterThanOrEqual(t.need - 1);
  }
});
