import {expect, test} from './support/test';
import {mockBackends} from './support/chart-fixtures';

test('T-1919 Charts browses and filters the existing ticker universe and opens the selected stock', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-26T06:30:00Z'));
  await mockBackends(page);
  const universeReads: string[] = [];
  await page.route('**/mia-backend/server/tickers/universe*', async route => {
    universeReads.push(route.request().method());
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items: [
      {symbol: 'RELIANCE', companyName: 'Reliance Industries'},
      {symbol: 'TCS', companyName: 'Tata Consultancy Services'},
      {symbol: 'INFY', companyName: 'Infosys'},
    ], total: 3, offline: false})});
  });
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  const search = page.getByRole('searchbox', {name: /Search stocks/});
  await expect(page.getByTestId('chart-pick-bar').getByRole('searchbox', {name: /Search stocks/})).toBeVisible();   // T-2340: above the charts
  await search.fill('t');
  await expect(page.getByTestId('chart-stock-results')).toContainText('Tata Consultancy Services');
  await search.fill('tata');
  const results = page.getByRole('list', {name: 'Available stocks'});
  await expect(results.getByRole('button')).toHaveCount(1);
  await expect(results).toContainText('TCS');
  await expect(results).not.toContainText('INFY');
  await results.getByRole('button', {name: /TCS/}).click();
  await expect(page.getByTestId('paired-chart-title').first()).toContainText('TCS');
  await expect(search).toHaveValue('');   // a pick closes the list
  expect(universeReads).toContain('GET');
  expect(universeReads).not.toContain('POST');
});
