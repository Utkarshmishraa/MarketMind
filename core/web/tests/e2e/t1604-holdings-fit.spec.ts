import {test, expect, type Page} from './support/test';
import {NOW, KITE_HOLDINGS, mockTrades} from './support/trades-fixtures';

// T-1604 (left by T-1576): on Trades › Holdings a one-share holding read "1 shares", the Kite holdings card was cut at
// 1366 (its allocation chart stacked above the legend pushed the table rows and the Trades link out of the 2 x 2 card),
// and at 1920 a 160 px band stood empty across the page (the allocation chart stopped at 300 px in a card 960 px tall).
// Found on the way: at 1920 a third holding card squeezed the Kite card into one row. SIMULATED Kite holdings, fixed
// clock. FUNCTIONAL: singular/plural follow the quantity; every Kite row and the Trades link are inside the card.
// UX: nothing cut; no empty rectangle over 10 % of the screen at 1366, 1673 and 1920.
const TWO = KITE_HOLDINGS.map(h => (h.symbol === 'RELIANCE' ? {...h, quantity: 1, pnl: 25} : h));   // SHIPWAVES 20000, RELIANCE 1
const THREE = [...KITE_HOLDINGS, {symbol: 'ITC', exchange: 'NSE', quantity: 1, avgPrice: 400, ltp: 410, pnl: 10, dayChangePct: 0.5}];

async function openHoldings(page: Page, holdings: unknown, w: number, h: number) {
  await mockTrades(page, {holdings});
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: w, height: h});
  await page.goto('/trades?tab=holdings');
  await expect(page.locator('[data-card="kite"]').getByTestId('kite-holdings-table')).toBeVisible({timeout: 40_000});
}

/** The Kite card shows all of itself: not cut ("more"), every table row and the Trades link inside the card body. */
async function expectKiteCardFits(page: Page) {
  const kite = page.locator('[data-card="kite"]');
  await expect(kite).not.toHaveAttribute('data-clipped', /.*/);
  const fit = await kite.evaluate(card => {
    const body = card.querySelector('.ui-card-body') as HTMLElement, b = body.getBoundingClientRect();
    const outside = [...card.querySelectorAll('tbody tr, a[href="/trades"]')].filter(e => {
      const r = e.getBoundingClientRect();
      return r.top < b.top - 1 || r.bottom > b.bottom + 1;
    }).map(e => (e.textContent || '').trim().slice(0, 30));
    // T-1095 (merged here by T-2307 from t1095-portfolio-card-columns.spec.ts): the table fits its card's width (the gate
    // on cfcd0612 measured its right edge at 1437 px in a 1366 px window) and nothing in the card scrolls sideways
    const table = card.querySelector('[data-testid="kite-holdings-table"]') as HTMLElement;
    const tiles = card.querySelector('[data-testid="kite-holding-tiles"]') as HTMLElement | null;
    return {overflow: body.scrollHeight - body.clientHeight, outside, bodyRight: b.right, tableRight: table.getBoundingClientRect().right,
      sideways: body.scrollWidth > body.clientWidth + 1 || Boolean(tiles && tiles.scrollWidth > tiles.clientWidth + 1)};
  });
  expect(fit.overflow, 'Kite card body scrollHeight <= clientHeight').toBeLessThanOrEqual(1);
  expect(fit.outside, 'rows or link outside the card').toEqual([]);
  expect(fit.tableRight, `table inside its card ${JSON.stringify(fit)}`).toBeLessThanOrEqual(fit.bodyRight + 1);
  expect(fit.sideways, 'no sideways scroll inside the Kite holdings card').toBe(false);
}

for (const [w, h] of [[1366, 768], [1673, 908], [1920, 1080]] as const) {
  test(`T-1604 Holdings at ${w}x${h}: "1 share", the Kite holdings card fits, no large empty band`, async ({page}) => {
    await openHoldings(page, TWO, w, h);
    const table = page.locator('[data-card="kite"]').getByTestId('kite-holdings-table');
    // FUNCTIONAL: one share is "1 share" in the table; more than one stays plural (T-2446 removed the per-holding cards)
    await expect(table.locator('tbody tr').filter({hasText: 'RELIANCE'}).locator('td').nth(1), 'the QTY cell').toHaveText('1 share');
    await expect(table.locator('tbody tr').filter({hasText: 'SHIPWAVES'}).locator('td').nth(1)).toHaveText('20000 shares');
    // T-2590 (owner 1 Nov 2026, from t1095): the manual-holdings import is deleted; no import control or imported list
    await expect(page.locator('input[type="file"]')).toHaveCount(0);
    await expect(page.getByTestId('portfolio-empty-import')).toHaveCount(0);
    await expect(page.locator('[data-card="kite"]').getByTestId('kite-holdings-table')).toHaveCount(1);
    // UX: the card is whole (T-2115 (owner 28-29 Oct): cards are as tall as their content and the page scrolls in its main container, so the old fill-the-screen bounds are retired)
    await expectKiteCardFits(page);
  });
}

test('T-1604 Holdings at 1920x1080 with three holdings: the Kite card keeps three rows and fits', async ({page}) => {
  await openHoldings(page, THREE, 1920, 1080);
  const kite = page.locator('[data-card="kite"]');
  await expect(kite.locator('tbody tr')).toHaveCount(3);
  await expectKiteCardFits(page);
});

// T-2307: "Kite holding price shows its close basis and timestamp" (text only) is in tests/holdings-kpis.test.jsx
