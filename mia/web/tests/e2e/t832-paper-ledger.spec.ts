import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const LIVE = {
  schema: 'paper_ledger/1', label: 'PAPER / SIMULATED', basis: 'PAPER', simulated: true, decision_support_only: true,
  status: 'OK', sessions: ['2026-10-16'], runs: [{session: '2026-10-16', built_at: '2026-10-17T02:00:00Z', rows: 45, live_rows: 40, open_rows: 5}],
  split: {rule: 'fixture split'}, excluded_non_live: {SIMULATED: 5}, live_rows: 40, min_n: 30,
  min_n_source: 'config/validation.yaml reporting.min_n', multiple_comparisons: 'No comparison in the LIVE ledger.',
  cells: [
    {family: 'Opening range', rule_version: 'v3', gate_verdict: 'PASS', split: 'development', status: 'OK', n: 40, min_n: 30,
      hits: 25, hit_rate: 0.625, hit_rate_ci: [0.47, 0.76], ci_level: 0.95,
      expectancy_r: {n: 35, mean: 0.24, ci: [0.1, 0.39]}, break_even_after_costs: 0.44},
    {family: 'Trend pullback', rule_version: 'v2', gate_verdict: 'REVIEW', split: 'holdout', status: 'INSUFFICIENT_SAMPLE', n: 4, min_n: 30,
      hits: 2, hit_rate: null, hit_rate_ci: null, ci_level: 0.95, expectancy_r: {n: 0, mean: null, ci: null}, note: 'INSUFFICIENT SAMPLE'},
  ],
};
async function mockLedger(page: Page) {
  await page.route('**/api/orchestrator/paper-ledger**', route => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify(LIVE),
  }));
}

test('T-832 Reference drawer navigates to the separate paper ledger page', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-17T04:15:00.000Z'));
  await page.route('**/api/market-insight/**', route => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({status: 'UNAVAILABLE'})}));
  await mockLedger(page);
  await page.goto(`${BASE_URL}/market-insight?q=ref`);
  await expect(page.getByTestId('market-insight-screen')).toBeVisible();
  // card fit (23 Oct): the Reference link is in the "Rules · Reference" card's drawer, not in the card
  await expect(page.locator('[data-card="ref"]').getByRole('link', {name: 'Open paper ledger'})).toHaveCount(0);
  await page.locator('[data-card="ref"] .ui-card-title').click();
  await page.locator('.ui-drawer[data-open="true"]').getByRole('link', {name: 'Open paper ledger'}).click();
  await expect(page.getByTestId('paper-ledger-page')).toBeVisible();
  await expect(page).toHaveTitle('Backtest · Paper · MarketMind');
});

// T-1070 (owner 19 Oct: the Dashboard's blue / orange card shade on every page, no plain white result text): a family
// with a positive result after costs is tinted blue with a blue expectancy; one without enough data stays plain.
