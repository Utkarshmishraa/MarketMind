import {test, expect} from './support/test';
import * as F from '../market-insight-fixtures.js';

// SIMULATED fixtures; deferred responses expose first-load state without sleeps.
for (const delayed of [true, false]) {
test(`T-773 ${delayed ? 'option chain loading is honest' : 'OI lots come from catalogue'}`, async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  let releaseProvider!: () => void, releaseChain!: () => void;
  const providerReady = new Promise<void>(resolve => {releaseProvider = resolve;});
  const chainReady = new Promise<void>(resolve => {releaseChain = resolve;});
  await page.route('**/*', async route => {
    const p = new URL(route.request().url()).pathname;
    if (!p.includes('/mia-backend/') && !p.startsWith('/api/')) return route.continue();
    if (p.endsWith('/contract-facts')) return route.fulfill({json: {symbols: {NIFTY: {symbol: 'NIFTY', state: 'FRESH', lot_size: 65}}}});
    if (p.endsWith('/fyers/status')) {await providerReady; return route.fulfill({json: F.PROVIDER});}
    if (p.endsWith('/option-chain/NIFTY')) {await chainReady; return route.fulfill({json: {...F.CHAIN, lot_size: undefined}});}
    if (p.endsWith('/market/session')) return route.fulfill({json: F.OPEN});
    if (p.endsWith('/market/indices')) return route.fulfill({json: F.INDICES});
    if (p.endsWith('/market-insight/context')) return route.fulfill({json: F.CONTEXT_CONFIG});
    if (p.endsWith('/analytics/NIFTY')) return route.fulfill({json: {...F.OI, strike_comparison: [{strike: 25000, ce_oi: 6500, pe_oi: 13000, is_atm: true}]}});
    if (p.endsWith('/atm-signals')) return route.fulfill({json: {...F.ATM, data: F.ATM.data.map(row => ({...row, lot_size: undefined}))}});
    return route.fulfill({json: {items: []}});
  });
  if (!delayed) {releaseProvider(); releaseChain();}
  await page.goto('/market-insight?mi=v2&q=q3');
  if (delayed) {
  const status = page.getByTestId('market-insight-kite-status');
  await expect(status).toContainText('KITE STATUS LOADING');
  await expect(page.getByText('Loading option chain…', {exact: true})).toBeVisible();
  await expect(page.getByTestId('market-insight-screen')).not.toContainText('KITE LOGGED OUT');
  releaseProvider();
  await expect(status).toContainText('KITE ACTIVE');
  await expect(page.getByText('Loading option chain…', {exact: true})).toBeVisible();
  releaseChain();
  }
  await expect(page.getByRole('group', {name: 'Contract', exact: true}).getByRole('button').first()).toBeVisible();
  await page.locator('[data-q="q1"]').click();
  // T-895: the ladder shows lots on hover; the strike table opens as a drawer
  await expect(page.locator('[data-testid="mi-ladder"] [data-strike="25000"]')).toHaveAttribute('title', /CE 0\.0\d L \(100 lots\) · PE 0\.13 L \(200 lots\)/);
  await page.locator('[data-drawer-launcher="oiTable"] button').click();
  const table = page.getByRole('table').filter({has: page.getByText('CE OI (L · lots)', {exact: true})});
  await expect(table).toContainText('100 lots');
  await expect(table).toContainText('200 lots');
  await expect(table).not.toContainText('lots n/a');
});

}
