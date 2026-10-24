import {test, expect, type Page} from './support/test';
import {NOW, OPEN_A, POSITIONS, mockTrades} from './support/trades-fixtures';

// T-1479 (design review 23 Oct, finding 4): the Trades list cut every NIFTY weekly name to "NIFTY 3rd w NOV 22…", so two
// rows that differ only by strike and CE/PE looked the same, and the selected trade's title was cut the same way. Now
// the name wraps to a second line and is never cut. SIMULATED long-symbol fixtures, fixed clock, the owner's 1366 and a
// 390 phone. FUNCTIONAL: every row shows its strike and CE/PE. UX: two NIFTY rows can be told apart without opening them.
const NAMES = ['NIFTY 3rd w NOV 22500 CE', 'NIFTY 3rd w NOV 22550 PE', 'BANKNIFTY 4th w NOV 56500 CE'];
const long = (id: string, name: string, extra: Record<string, unknown> = {}) => ({...OPEN_A, id, underlying: name.split(' ')[0],
  display_name: `${name} (SIMULATED)`, tradingsymbol: name.replace(/\W/g, ''), option_type: name.slice(-2), ...extra});
const POS = {...POSITIONS, items: [long('N1', NAMES[0]), long('N2', NAMES[1], {ltp: 6.2, pnl: -600, unrealised: -600, gross_since_entry: -600}),
  long('B1', NAMES[2], {ltp: 7.1, pnl: 250, unrealised: 250, gross_since_entry: 250})]};

/** Text boxes that cut their own text: wider than their box, or taller than the row that holds them. */
async function cutNames(page: Page) {
  return page.locator('[data-testid="trade-row"] [data-quick-view="name"], [data-testid="trade-head"] h2').evaluateAll(els => els.flatMap(e => {
    const row = (e.closest('[data-testid="trade-row"]') || e.closest('[data-testid="trade-head"]')) as HTMLElement;
    const r = e.getBoundingClientRect(), b = row.getBoundingClientRect();
    const cut = e.scrollWidth > e.clientWidth + 1 || r.bottom > b.bottom + 1 || r.right > b.right + 1 || getComputedStyle(e).textOverflow === 'ellipsis' && e.scrollWidth > e.clientWidth;
    return cut ? [`${e.textContent} ${e.scrollWidth}>${e.clientWidth} bottom ${Math.round(r.bottom)}>${Math.round(b.bottom)}`] : [];
  }));
}

for (const [w, h] of [[1366, 768], [390, 844]] as const) {
  test(`T-1479 at ${w}x${h}: every trade name shows its strike and CE/PE, nothing cut, in the list and the title`, async ({page}) => {
    await mockTrades(page, {positions: POS});
    await page.clock.setFixedTime(NOW);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/personal-trades');
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
    for (const name of NAMES) {
      const row = page.getByTestId('trade-row').filter({hasText: name});
      await expect(row, name).toHaveCount(1);
      await row.scrollIntoViewIfNeeded();
      await expect(row.locator('[data-quick-view="name"]'), name).toBeVisible();
    }
    expect(await cutNames(page), 'cut names in the list').toEqual([]);
    // the two NIFTY rows differ in what the trader sees (strike and type), not only in the tooltip
    const shown = await page.getByTestId('trade-row').locator('[data-quick-view="name"]').allInnerTexts();
    for (const name of NAMES) expect(shown.some(t => t.replace(/\s+/g, ' ').includes(name)), name).toBe(true);
    // the selected trade's title: the full name
    await page.getByTestId('trade-row').filter({hasText: NAMES[1]}).click();
    const head = page.getByTestId('trade-head').locator('h2');
    await expect(head).toContainText(NAMES[1]);
    expect(await cutNames(page), 'cut names after selecting').toEqual([]);
  });
}
