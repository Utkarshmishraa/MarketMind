import {test, expect, type Page} from './support/test';
import {NOW, KITE_HOLDINGS, mockTrades} from './support/trades-fixtures';
import {emptyAreaRatio} from './support/empty-area';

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
  await page.goto('/portfolio');
  await expect(page.locator('[data-card="kite"]').getByTestId('kite-holdings-table')).toBeVisible({timeout: 40_000});
}

/** The Kite card shows all of itself: not cut ("more"), every table row and the Trades link inside the card body. */
async function expectKiteCardFits(page: Page) {
  const kite = page.locator('[data-card="kite"]');
  await expect(kite).not.toHaveAttribute('data-clipped', /.*/);
  const fit = await kite.evaluate(card => {
    const body = card.querySelector('.ui-card-body') as HTMLElement, b = body.getBoundingClientRect();
    const outside = [...card.querySelectorAll('tbody tr, a[href="/personal-trades"]')].filter(e => {
      const r = e.getBoundingClientRect();
      return r.top < b.top - 1 || r.bottom > b.bottom + 1;
    }).map(e => (e.textContent || '').trim().slice(0, 30));
    return {overflow: body.scrollHeight - body.clientHeight, outside};
  });
  expect(fit.overflow, 'Kite card body scrollHeight <= clientHeight').toBeLessThanOrEqual(1);
  expect(fit.outside, 'rows or link outside the card').toEqual([]);
}

for (const [w, h] of [[1366, 768], [1673, 908], [1920, 1080]] as const) {
  test(`T-1604 Holdings at ${w}x${h}: "1 share", the Kite holdings card fits, no large empty band`, async ({page}) => {
    await openHoldings(page, TWO, w, h);
    const table = page.locator('[data-card="kite"]').getByTestId('kite-holdings-table');
    // FUNCTIONAL: one share is "1 share" in the table and on its card; more than one stays plural
    await expect(table.locator('tbody tr').filter({hasText: 'RELIANCE'}).locator('td').nth(1), 'the QTY cell').toHaveText('1 share');
    await expect(table.locator('tbody tr').filter({hasText: 'SHIPWAVES'}).locator('td').nth(1)).toHaveText('20000 shares');
    await expect(page.locator('[data-card^="h-RELIANCE"]')).toContainText('1 share at');
    await expect(page.locator('[data-card^="h-SHIPWAVES"]')).toContainText('20000 shares at');
    // UX: the card is whole and the page has no large empty band
    await expectKiteCardFits(page);
    const empty = await emptyAreaRatio(page);
    expect(empty.ratio, `largest empty rectangle ${JSON.stringify(empty.box)}`).toBeLessThanOrEqual(0.10);
  });
}

test('T-1604 Holdings at 1920x1080 with three holdings: the Kite card keeps three rows under the holding cards and fits', async ({page}) => {
  await openHoldings(page, THREE, 1920, 1080);
  const kite = page.locator('[data-card="kite"]');
  await expect(kite).toHaveAttribute('data-rows', '3');
  await expectKiteCardFits(page);
  const empty = await emptyAreaRatio(page);
  expect(empty.ratio, `largest empty rectangle ${JSON.stringify(empty.box)}`).toBeLessThanOrEqual(0.10);
});

test('Kite holding price shows its close basis and timestamp', async ({page}) => {
  const holdings = KITE_HOLDINGS.map(row => row.symbol === 'RELIANCE'
    ? {...row, priceBasis: 'close', priceAsOf: '2026-10-23T10:29:00Z'} : row);
  await mockTrades(page, {holdings});
  await page.clock.setFixedTime(new Date('2026-10-23T11:00:00Z'));
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/portfolio');
  const reliance = page.getByTestId('kite-holdings-table').locator('tbody tr').filter({hasText: 'RELIANCE'});
  await expect(reliance.getByTestId('quote-age')).toHaveText('close 23 Oct, 15:59');
});
