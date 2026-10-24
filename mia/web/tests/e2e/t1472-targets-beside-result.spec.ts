import {test, expect, type Page} from './support/test';
import {NOW, mockTrades} from './support/trades-fixtures';

// T-1472 (owner 23 Oct 2026): on Trades > the selected trade, "Targets & stop" and the result card sit next to each other
// in the same row at 1366 and 1673 (open trade: the running P&L; closed trade: the result and its outcome), and (owner
// 20:35, "no scroll in targets card") the Targets & stop card never scrolls: every level (targets, now / exit, entry,
// stop, invalidation) is visible in it with its rupees per lot. SIMULATED fixtures, fixed clock. Fails on the old cards:
// the targets card hid about 300 px behind a scrollbar, had no per-lot column, and a closed trade's outcome was a separate
// card further down.

async function openTrade(page: Page, w: number, h: number, which: 'open' | 'closed') {
  await mockTrades(page);
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: w, height: h});
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  if (which === 'open') await page.getByTestId('lane-open').getByTestId('trade-row').filter({hasText: 'KALYANKJIL'}).click();
  else await page.getByTestId('lane-closed-today').getByTestId('trade-row').filter({hasText: 'FEDERALBNK OCT 200 CE'}).click();
  await expect(page.locator('[data-card="targets"]').getByTestId('price-ladder')).toBeVisible();
}

const box = (page: Page, id: string) => page.locator(`[data-card="${id}"]`).evaluate(e => {
  const r = e.getBoundingClientRect();
  return {left: Math.round(r.left), right: Math.round(r.right), top: Math.round(r.top), bottom: Math.round(r.bottom)};
});

const CASES = {
  open: {levels: ['t3', 't2', 't1', 'now', 'entry', 'stop', 'invalid'], money: '+₹405.00', basis: 'before charges', perLot: {t1: '+1,050', t3: '+3,350', stop: '−1,275'}},
  closed: {levels: ['t3', 't2', 't1', 'exit', 'entry', 'stop0', 'invalid'], money: '+₹2,930.50', basis: 'net after charges', perLot: {t1: '+3,000', t2: '+5,500', stop0: '−2,500'}},
} as const;

for (const [w, h] of [[1366, 768], [1673, 908]] as const) for (const which of ['open', 'closed'] as const) {
  test(`T-1472 ${which} trade at ${w}x${h}: Targets & stop beside the result card, every level visible, no scrollbar`, async ({page}) => {
    await openTrade(page, w, h, which);
    const c = CASES[which];
    // the grid settles after its measuring pass (two animation frames); wait for the final placement, then compare
    await expect.poll(async () => (await box(page, 'now')).top - (await box(page, 'targets')).top, {timeout: 5000}).toBe(0);
    const targets = await box(page, 'targets');
    const result = await box(page, 'now');
    expect(result.top, 'same row').toBe(targets.top);
    expect(result.left, 'the result card is the next column, right of Targets & stop').toBeGreaterThan(targets.right);
    expect(result.left - targets.right, 'adjacent: only the grid gap between them').toBeLessThanOrEqual(16);
    // the result card: running P&L for an open trade; result, net and the rule outcome for a closed one
    const card = page.locator('[data-card="now"]');
    await expect(card.locator('.ui-card-title')).toHaveText(which === 'open' ? 'Now' : 'Result and outcome');
    await expect(card.getByTestId('trade-summary')).toContainText(c.money);
    await expect(card.getByTestId('trade-summary')).toContainText(c.basis);
    if (which === 'closed') {
      await expect(card.getByTestId('rule-tally')).toBeVisible();
      await expect(page.locator('[data-card="outcome"]'), 'the outcome is part of the result card').toHaveCount(0);
    }
    // no scrollbar in the targets card, and every level is inside its visible body
    const body = page.locator('[data-card="targets"] .ui-card-body');
    const overflow = await body.evaluate(e => e.scrollHeight - e.clientHeight);
    expect(overflow, 'Targets & stop scrollHeight <= clientHeight + 1').toBeLessThanOrEqual(1);
    const bodyBox = await body.evaluate(e => { const r = e.getBoundingClientRect(); return {top: r.top, bottom: r.bottom}; });
    for (const key of c.levels) {
      const row = page.getByTestId(`ladder-${key}`);
      await expect(row, `level ${key}`).toBeVisible();
      const r = await row.evaluate(e => { const b = e.getBoundingClientRect(); return {top: b.top, bottom: b.bottom}; });
      expect(r.top, `level ${key} inside the card`).toBeGreaterThanOrEqual(bodyBox.top - 1);
      expect(r.bottom, `level ${key} inside the card`).toBeLessThanOrEqual(bodyBox.bottom + 1);
    }
    // no level name or figure is cut (ellipsis) in the narrow card
    const cut = await page.locator('[data-card="targets"] [data-testid="price-ladder"] li > span').evaluateAll(els => els
      .filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent));
    expect(cut, 'cut ladder text').toEqual([]);
    // rupees per lot for each priced level (lot size from the payload: 500 and 5,000; the header says ₹ once)
    for (const [key, rupees] of Object.entries(c.perLot)) await expect(page.getByTestId(`ladder-${key}-lot`)).toHaveText(rupees);
    await expect(page.locator('[data-card="targets"] [data-testid="price-ladder"]')).toContainText('Level · premium ₹');
    await expect(page.locator('[data-card="targets"] .ui-card-body')).toContainText('Per lot');
  });
}
