import {test, expect} from './support/test';
import {AT, MEMBERS, change, mockBackends} from './support/dashboard-fixtures';

// T-1328 (live 22 Oct 11:52-12:38 IST): switching the heatmap index (NIFTY 200 / MIDCAP 50 / NIFTY 50) answered 503 at
// the Kite quote limit, the panel sat on "Loading NIFTY 200 companies…" for over 6 s, and the heading, Sectors and
// Biggest moves still named the old index. SIMULATED backends, fixed clock.
// FUNCTIONAL: the heading names the picked index at once; the cards whose figures still come from the old list say so;
// quotes the server is still fetching (PENDING) read "loading…" and are asked for again within seconds; a batch the
// market-data service could not answer shows the service's reason, never "Kite session needs a refresh".
// UX: the trader sees which index the map is, which tiles are still loading, and why prices are old.
// Fails on the old page: the heading stayed "NIFTY 50 heatmap", PENDING tiles read "no quote" until the next 15 s poll.
const NEXT = MEMBERS.slice(0, 20).map(row => ({...row, name: `${row.symbol} Ltd. (fixture, NIFTY 100)`}));
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

test('T-1328 heatmap index switch: heading follows the pick, still-loading quotes are re-read, reasons are honest', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  let release: () => void = () => {};
  const held = new Promise<void>(r => { release = r; });
  await page.route('**/mia-backend/server/broker/kite/dashboard/members*', async route => {
    if (new URL(route.request().url()).searchParams.get('symbol') !== 'NIFTY 100') return route.fallback();
    await held;   // the new list is slow
    return route.fulfill(json({status: 'AVAILABLE', source: 'fixture', members: NEXT}));
  });
  let reads = 0;
  await page.route('**/mia-backend/server/broker/kite/dashboard/quotes*', route => {
    const asked = new URL(route.request().url()).searchParams.getAll('symbols');
    if (!asked.includes('NSE:HDFCBANK') || asked.length !== NEXT.length) return route.fallback();
    reads += 1;
    // first answer: half the companies still being fetched by the market-data service; then all of them
    return route.fulfill(json({quotes: asked.map((instrument, i) => (reads === 1 && i % 2
      ? {instrument, status: 'PENDING'}
      : {instrument, last_price: 1500, change_pct: change(instrument), status: 'VALID', timestamp: AT}))}));
  });
  await page.goto('/dashboard');
  const heat = page.locator('[data-card="heat"]');
  await expect(heat.locator('.ui-card-title')).toHaveText('NIFTY 50 heatmap', {timeout: 30_000});
  await page.getByLabel('Heatmap index', {exact: true}).selectOption('NSE:NIFTY 100');

  // the heading follows the pick at once; the cards still drawn from the old list say so
  await expect(heat.locator('.ui-card-title')).toHaveText('NIFTY 100 heatmap');
  await expect(page.getByTestId('heat-switching')).toHaveText('Loading NIFTY 100 companies… the map below is still NIFTY 50.');
  await expect(page.locator('[data-card="sectors"]').locator('.ui-card-title')).toHaveText(/Sectors · NIFTY 50 \(loading NIFTY 100\)/);
  await expect(page.locator('[data-card="moves"]').locator('.ui-card-title')).toHaveText(/Biggest moves · NIFTY 50 \(loading NIFTY 100\)/);

  release();
  await expect(page.getByTestId('heatmap')).toHaveAttribute('aria-label', 'NIFTY 100 companies, price move only');
  await expect(page.locator('[data-card="sectors"]').locator('.ui-card-title')).toHaveText(/Sectors · NIFTY 100$/);
  await expect(heat.getByRole('status').filter({hasText: '10 of 20 quotes still loading from Kite…'})).toBeVisible();
  await expect(heat.locator('[data-pending]').first()).toContainText('loading…');
  // asked again within seconds (UNIVERSE_RETRY), not at the next 15 s poll: every tile priced, the notice gone
  await expect(heat.locator('[data-pending]')).toHaveCount(0, {timeout: 8_000});
  await expect(heat.getByText(/quotes still loading/)).toHaveCount(0);
  expect(reads).toBe(2);
});

test('T-1328 a batch the market-data service could not answer shows its reason and the held prices', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.route('**/mia-backend/server/broker/kite/dashboard/quotes*', route => {
    const asked = new URL(route.request().url()).searchParams.getAll('symbols');
    return route.fulfill(json({error: 'Kite quote budget busy (HTTP 503)', quotes: asked.map(instrument => (instrument === 'NSE:RELIANCE'
      ? {instrument, last_price: 1500, change_pct: 1.2, status: 'STALE', timestamp: AT} : {instrument, status: 'PENDING'}))}));
  });
  await page.goto('/dashboard');
  const heat = page.locator('[data-card="heat"]');
  await expect(heat.getByRole('status').filter({hasText: 'Kite quote budget busy (HTTP 503)'})).toBeVisible({timeout: 30_000});
  await expect(heat).not.toContainText('Kite session needs a refresh');
  await expect(heat.getByRole('button', {name: /^RELIANCE ▲ \+1\.20%/})).toBeVisible();
  await expect(heat.locator('[data-pending]').first()).toContainText('loading…');
});
