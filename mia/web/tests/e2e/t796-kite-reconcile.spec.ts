import {test, expect} from './support/test';

// T-1394: on a phone the template grid has 1 column x LAYOUT.rows slots, so the later cards sit behind the "More (n)" card;
// open it and read the card's section there (data-more-item), else the card itself.
async function cardLocator(page: import('@playwright/test').Page, id: string) {
  const card = page.locator(`[data-card="${id}"]`);
  const more = page.locator('[data-card="more"]');
  await expect(card.or(more).first()).toBeVisible({timeout: 30_000});
  if (await card.count()) return card;
  await more.click();
  return page.locator(`.ui-drawer[data-open="true"] [data-more-item="${id}"]`);
}

// T-796 (user 15 Oct 12:50 "Trades values are completely mismatching"): Kite's Positions tab averages every buy of the
// day and its P&L includes lots already sold; MIA shows the open leg (FIFO). The page must show Kite's own figures with
// their basis and reconcile the day total, never present MIA's leg average as "what Kite shows". SIMULATED data.
const AT = '2026-10-15T07:22:00Z';
const position = {id: 'p22900', status: 'OPEN', tradingsymbol: 'NIFTY26O1922900CE', display_name: 'NIFTY 19th w OCT 22900 CE', underlying: 'NIFTY',
  exchange: 'NFO', kind: 'OPTION', option_type: 'CE', product: 'NRML', side: 'BUY', quantity: 130, lot_size: 65, lots: 2, max_quantity: 130,
  avg_price: 182.025, ltp: 189.9, pnl: 1023.75, unrealised: 1023.75, realised: 0, gross_since_entry: 1023.75, gross_since_entry_basis: 'FILLS_FIFO_V1',
  opened_at: '2026-10-15T06:18:50Z', levels: {status: 'UNAVAILABLE', stop: null, targets: [], reasons: ['SIMULATED']},
  risk_now: {stop: null, r_multiple_now: null}, events: []};
const closed = [
  {...position, id:'closed22900', status:'CLOSED', quantity:65, avg_price:144.15, realised:-1153.75},
  {...position, id:'closed22650', tradingsymbol:'NIFTY26O1922650CE', status:'CLOSED', quantity:260, realised:17069},
  {...position, id:'pe1', tradingsymbol:'NIFTY26O1923000PE', status:'CLOSED', quantity:65, avg_price:100, realised:650},
  {...position, id:'pe2', tradingsymbol:'NIFTY26O1923000PE', status:'CLOSED', quantity:65, avg_price:120, realised:-650}];
const kite = {status: 'success', source: 'KITE', net: [
  {tradingsymbol: 'NIFTY26O1922900CE', quantity: 130, average_price: 169.4, buy_quantity: 195, sell_quantity: 65, last_price: 189.1, pnl: -234, overnight_quantity: 0},
  {tradingsymbol: 'NIFTY26O1922650CE', quantity: 0, average_price: 0, buy_quantity: 260, sell_quantity: 260, pnl: 17069, overnight_quantity: 0},
  {tradingsymbol:'NIFTY26O1923000PE',quantity:0,buy_quantity:130,sell_quantity:130,pnl:0}]};

for (const width of [1366, 390]) {
test(`T-796 T-798 T-805 Trades shows Kite position figures with their basis and reconciles the day total at ${width}px`, async ({page}) => {
  await page.setViewportSize({width, height: 844});
  await page.clock.setFixedTime(new Date(AT));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (!url.pathname.includes('/mia-backend/') && !url.pathname.startsWith('/api/')) return route.continue();
    const p = url.pathname;
    if (p.endsWith('/broker/kite/positions')) return route.fulfill({json: kite});
    if (p.endsWith('/personal/positions')) return route.fulfill({json: {as_of: AT, source: 'SIMULATED', items: [position, ...closed],
      sync: {last_sync_status: 'OK', last_sync_at: AT, last_ok_sync_at: AT}, day: {entries_today: 2, realised: 17069 - 1153.75, total: 99999}, quote: {state: 'LIVE', as_of: AT}}});
    if (p.endsWith('/personal/trades')) return route.fulfill({json: {as_of: AT, items: []}});
    if (p.endsWith('/personal/prices')) return route.fulfill({json: {as_of: AT, items: []}});
    if (p.endsWith('/kite/status')) return route.fulfill({json: {connected: true, hasCredentials: true}});
    if (p.endsWith('/session/mode')) return route.fulfill({json: {mode: 'LIVE', calendar_verified: true, schedule: {verified: true, new_alerts_allowed: true, segments: {FO: {continuous: ['09:15', '15:40']}}}}});
    if (p.endsWith('/risk-day')) return route.fulfill({json: {status: 'AVAILABLE', budget: {daily_limit: 300}, legs: []}});
    if (p.endsWith('/risk-budget')) return route.fulfill({json: {one_r: 100, equity: 5000, confirmed: true}});
    return route.fulfill({json: {items: [], settings: []}});
  });
  await page.goto('/personal-trades');
  const pill = page.getByTestId('reconcile-state');
  // live 23 Oct: the pill says the verdict in its slot (the two totals were cut off); both totals lead its tooltip
  await expect(pill).toHaveText('Reconcile: match');
  await expect(pill).toHaveAttribute('title', /^Reconcile: Kite ₹16,939 · MIA ₹16,939 · match\. /);   // Kite re-priced at the live 189.90
  await expect(pill).toHaveAttribute('data-state', 'match');
  const before = await page.evaluate(() => document.documentElement.scrollHeight);
  await pill.click();
  const breakdown = page.getByTestId('reconcile-breakdown');
  await expect(breakdown).toBeVisible();
  await expect(pill).toHaveAttribute('aria-expanded', 'true');
  await expect(breakdown.locator('[data-contract="NIFTY26O1923000PE"]')).toContainText('Closed leg 1');
  await expect(breakdown.locator('[data-contract="NIFTY26O1923000PE"]')).toContainText('Closed leg 2');
  await expect(breakdown.locator('[data-contract="NIFTY26O1923000PE"]')).toContainText('+₹650.00');
  await expect(breakdown.locator('[data-contract="NIFTY26O1923000PE"]')).toContainText('−₹650.00');
  await expect(breakdown).toContainText('all 195 units bought today; includes 65 sold today');
  await expect(breakdown.locator('tfoot')).toContainText('+₹16,939.00');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBe(before);
  await page.keyboard.press('Escape');
  await expect(breakdown).toHaveCount(0);
  await expect(pill).toBeFocused();
  const row = page.getByTestId('trade-row').first();
  const average = row.getByRole('listitem').filter({hasText: 'Avg'});
  await expect(average).toHaveAttribute('title', 'MIA open lots average (FIFO)');
  await expect(average).toContainText('182.03');
  await expect(average).toContainText('Kite 169.40');
  await expect(average.getByText('Kite 169.40')).toHaveAttribute('title', /all of today's buys; includes 65 sold today/);
  // T-1394 port: the row's level items are one text each ("· R —"), so the R item is found by its label text
  const r = row.getByRole('listitem').filter({hasText: /(^|·\s*)R\s/});
  const box = await r.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.height).toBeLessThanOrEqual(20);
  expect(await row.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  // T-1394 port: the trade file's fills step is the "Fills and orders" card (its lead line now also names the lots: 2 × 65)
  const file = await cardLocator(page, 'trade');
  await expect(file).toContainText('Open lots (FIFO from your fills): BUY 130');
  await expect(file).toContainText('at an average ₹182.03');
  await expect(file).toContainText("Kite position: average ₹169.40, P&L −₹130.00 at the live price (all of today's buys; includes 65 sold today)");
  await expect(file).not.toContainText('As Kite shows it');
});

}
