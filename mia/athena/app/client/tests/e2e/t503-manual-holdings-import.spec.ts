import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

const LEGACY_ROWS = [
  {id: 'fixture-1', instrument: 'INFY', name: 'Infosys Ltd', isin: 'INE009A01021', qty: 10, avgCost: 1400.5,
    ltp: 1500.25, invested: 14005, curVal: 15002.5, pnl: 997.5, netChg: 7.12, dayChg: -0.4},
];

test('manual holdings move to the server before their old browser copy is cleared', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await page.addInitScript(rows => localStorage.setItem('athena_portfolio_holdings', JSON.stringify(rows)), LEGACY_ROWS);

  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  let releaseImport!: () => void;
  let importStarted!: () => void;
  const started = new Promise<void>(resolve => { importStarted = resolve; });
  const confirmed = new Promise<void>(resolve => { releaseImport = resolve; });
  let importCalls = 0;

  await page.route('**/zerodha/holdings/manual**', async route => {
    if (route.request().method() === 'GET') {
      return route.fulfill(json({rows: [], count: 0, source: 'manual-store', updatedAt: null, migratedAt: null, rupees: true}));
    }
    if (route.request().method() === 'POST') {
      importCalls++;
      importStarted();
      await confirmed;
      return route.fulfill(json({rows: LEGACY_ROWS, count: 1, source: 'manual-store', updatedAt: '2026-10-08T06:11:58Z',
        migratedAt: '2026-10-08T06:11:58Z', imported: 1, skipped: 0, alreadyMigrated: false, rupees: true}));
    }
    return route.fulfill({status: 405, body: ''});
  });
  await page.route('**/broker/kite/status', route => route.fulfill(json({connected: true})));
  await page.route('**/zerodha/holdings?*', route => route.fulfill(json([])));

  const importRequest = page.waitForRequest(request => {
    const url = new URL(request.url());
    return url.pathname.endsWith('/zerodha/holdings/manual/import') && request.method() === 'POST';
  }, {timeout: 10_000});
  await page.goto('/portfolio');
  await importRequest;
  await started;
  expect(await page.evaluate(() => localStorage.getItem('athena_portfolio_holdings'))).not.toBeNull();

  releaseImport();
  await expect.poll(() => page.evaluate(() => localStorage.getItem('athena_portfolio_holdings'))).toBeNull();
  await expect(page.getByText('INFY', {exact: true}).first()).toBeVisible();
  expect(importCalls).toBe(1);
  expect(new URL(page.url()).origin).toBe(new URL(BASE_URL).origin);
});
