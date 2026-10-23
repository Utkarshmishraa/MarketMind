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
const REPLAY = {
  schema: 'paper_ledger/1', label: 'REPLAY / SIMULATED', basis: 'REPLAY', kind: 'REPLAY', simulated: true,
  decision_support_only: true, status: 'OK', sessions: ['2026-10-16'], min_n: 30,
  cells: [{family: 'Opening range', rule_version: 'v4 candidate', rule_version_id: 'candidate-v4', source_rule_version: 'v3',
    gate_verdict: 'PASS', split: 'holdout', status: 'OK', n: 32, hits: 20, hit_rate: 0.625, hit_rate_ci: [0.44, 0.78],
    ci_level: 0.95, expectancy_r: {n: 30, mean: 0.2, ci: [0.04, 0.37]}}],
  totals: [],
};
const SESSION = {
  schema: 'paper_ledger/1', label: 'PAPER / SIMULATED', basis: 'PAPER', simulated: true, decision_support_only: true,
  status: 'OK', session: '2026-10-16', run: {session: '2026-10-16', built_at: '2026-10-17T02:00:00Z', rows: 1, live_rows: 1, open_rows: 0},
  items: [{idea_id: 'fixture-idea-1', session: '2026-10-16', provenance: 'LIVE', basis: 'PAPER', family: 'Opening range',
    rule_version: 'v3', gate_verdict: 'PASS', kind: 'OPTIONS', side: 'BUY', symbol: 'NIFTY', tradingsymbol: 'NIFTY26OCT25000CE',
    horizon: 'INTRADAY', entry_at: '2026-10-16T04:20:00Z', card_entry: 120, stop: 108, target_1: 144, outcome: 'T1_BEFORE_STOP',
    status: 'CLOSED', exit_type: 'TARGET_1', net_r: 1.8, entry_fill_basis: 'TAPE', exit_fill_basis: 'CANDLE'}],
};
const REPLAY_SESSION = {...SESSION, label: 'REPLAY / SIMULATED', basis: 'REPLAY', kind: 'REPLAY',
  items: SESSION.items.map(item => ({...item, provenance: 'REPLAY', basis: 'REPLAY', rule_version: 'v4 candidate', rule_version_id: 'candidate-v4'}))};

async function mockLedger(page: Page) {
  await page.route('**/api/orchestrator/paper-ledger**', route => {
    const url = new URL(route.request().url());
    const replay = url.searchParams.get('kind') === 'REPLAY';
    const body = url.pathname.includes('/sessions/') ? (replay ? REPLAY_SESSION : SESSION) : replay ? REPLAY : LIVE;
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  });
}

test('T-1096 / T-1399 paper results and the header (Backtest › Paper tab) identify the current page', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-17T04:15:00.000Z'));
  await mockLedger(page);
  await page.goto(`${BASE_URL}/paper-ledger`);

  await expect(page).toHaveTitle('Backtest · Paper · MarketMind');   // T-1403: the page title row is the header tab
  await expect(page.getByTestId('paper-ledger-page')).toBeVisible();
  await expect(page.getByTestId('shell-header').getByRole('link', {name: 'Backtest'})).toHaveAttribute('aria-current', 'page');
  const navLedger = page.getByTestId('page-tabs').getByRole('link', {name: 'Paper'});
  await expect(navLedger).toBeVisible();
  await expect(navLedger).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('paper-ledger-banner')).toContainText('PAPER / SIMULATED');
  await expect(page.getByTestId('paper-ledger-banner')).toContainText('Decision support only');
  await expect(page.getByTestId('ledger-cell-opening-range-v3')).toContainText('25 of 40');
  await expect(page.getByTestId('ledger-cell-opening-range-v3')).toContainText('0.24 R');
  await expect(page.getByRole('progressbar', {name: /95% Wilson confidence interval/i})).toBeVisible();
  await expect(page.getByTestId('ledger-cell-trend-pullback-v2')).toContainText('Too few trades to judge');
  await expect(page.getByTestId('ledger-cell-trend-pullback-v2')).not.toContainText('hit rate');

  await page.getByRole('button', {name: 'Replay scores'}).click();
  await expect(page.getByTestId('paper-ledger-banner')).toContainText('REPLAY / SIMULATED');
  await expect(page.getByTestId('ledger-cell-opening-range-candidate-v4')).toBeVisible();
  await expect(page.getByTestId('ledger-cell-opening-range-v3')).toHaveCount(0);

  await page.getByLabel('Session date').selectOption('2026-10-16');
  await page.getByRole('button', {name: 'Show session'}).click();
  await expect(page.getByTestId('paper-ledger-banner')).toContainText('REPLAY / SIMULATED');
  await expect(page.getByTestId('paper-ledger-session')).toContainText('NIFTY26OCT25000CE');
  await expect(page.getByTestId('paper-ledger-session')).toContainText('t1 before stop');
});

test('Market Insight Reference links to the separate paper ledger page', async ({page}) => {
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
test('T-1070 paper cards carry the Dashboard result shade', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mockLedger(page);
  await page.goto(`${BASE_URL}/paper-ledger`);
  const good = page.getByTestId('ledger-cell-opening-range-v3');
  await expect(good).toHaveAttribute('data-result', 'good');
  await expect(page.getByTestId('ledger-cell-trend-pullback-v2')).not.toHaveAttribute('data-result', /.+/);
  const colours = await good.evaluate(el => {
    const root = getComputedStyle(document.documentElement);
    const probe = document.createElement('i'); probe.style.color = root.getPropertyValue('--up').trim(); document.body.append(probe);
    const up = getComputedStyle(probe).color; probe.remove();
    return {up, strong: getComputedStyle(el.querySelector('strong')!).color, bg: getComputedStyle(el).backgroundColor,
      plain: getComputedStyle(document.querySelector('[data-testid="ledger-cell-trend-pullback-v2"]')!).backgroundColor};
  });
  expect(colours.strong, 'the result is in the up colour, not white').toBe(colours.up);
  expect(colours.bg, 'the card is tinted, unlike a card without a result').not.toBe(colours.plain);
});
