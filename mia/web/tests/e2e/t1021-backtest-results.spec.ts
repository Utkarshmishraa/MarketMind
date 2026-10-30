import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {expectAtMostFraction, expectInside, viewport} from './support/layout-relations';

// T-1021 (owner 18 Oct): "we are doing so much back testing and yet the back testing page looks dead empty". The page
// now leads with the nightly run per idea family (fixture figures, replay-labelled; unknown never shown as 0).
const FIXED_NOW = new Date('2026-10-19T09:00:00+05:30');
const FAMILIES = {
  state: 'OK', config_version: 'e19781d65813',
  run: {run_id: 'r1', started_at: '2026-10-17T19:31:00Z', finished_at: '2026-10-17T19:50:00Z', status: 'COMPLETE'},
  freshness: {state: 'CURRENT', stale: false},
  basis: 'Modelled trades on the development sessions (the gate\'s basis), expectancy in net rupees per trade after modelled costs; certification = first holdout verdict. Replay data, not live results.',
  families: [
    {family: 'STAGED_BREAKOUT', side: 'CE', trades: 49514, expectancy_rs: -438.7, t1_rate: 0.5622, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED',
      examples: {wins: [{rank: 0, symbol: 'NIFTY', contract: 'NIFTY26OCT25200CE', entry_at: '2026-10-01T10:15:00+05:30', entry: 120, stop: 108, t1: 140, outcome: 'T1_BEFORE_STOP', net_rupees: 1210}],
        losses: [{rank: 0, symbol: 'RELIANCE', contract: 'RELIANCE', entry_at: '2026-09-30T11:00:00+05:30', entry: 1400, stop: 1388, t1: 1424, outcome: 'STOP_FIRST', exit_reason: 'STOP', net_rupees: -840}]}},
    {family: 'INTRADAY_BREAKDOWN', side: 'PE', trades: 0, expectancy_rs: null, t1_rate: null, from_session: null, to_session: null, certification: 'NOT_CERTIFIED'},
  ],
};

async function mock(page: import('@playwright/test').Page, families: unknown) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/api/orchestrator/backtest/families')) return route.fulfill({json: families});
    if (url.pathname.endsWith('/api/orchestrator/paper-ledger')) {
      const kind = url.searchParams.get('kind');
      const live = kind === 'LIVE';
      return route.fulfill({json: {status: 'OK', kind: kind || 'LIVE', live_rows: 198, min_n: 30, freshness: {stale: live},
        runs: [{built_at: live ? '2026-10-18T17:17:00+05:30' : '2026-10-18T17:30:00+05:30'}],
        cells: [{family: live ? 'STAGED_BREAKOUT' : 'REPLAY_BREAKOUT', rule_version: 'r3', gate_verdict: 'PASS', split: live ? 'HOLDOUT' : 'REPLAY',
          status: 'OK', n: 40, hits: 25, min_n: 30, hit_rate: 0.625, hit_rate_ci: [0.47, 0.76], ci_level: 0.95,
          expectancy_r: {n: 35, mean: 0.24}}]}});
    }
    if (url.pathname.includes('/api/backtest/runs')) return route.fulfill({json: {runs: []}});
    return route.fulfill({status: 503, json: {detail: 'not mocked'}});
  });
}

// T-1403 P6: Backtest is the one-layout template (tabs Idea families · Paper · Test a day · Run a test in the header);
// the nightly results are one card per family and side, the paper scores are the Paper tab (t1394-backtest.spec.ts
// checks the layout); the behaviours below stay.
test('T-984 LIVE paper scores and REPLAY studies stay separate (Backtest › Paper)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mock(page, FAMILIES);
  await page.goto('/paper-ledger');
  await expect(page.getByTestId('paper-ledger-banner')).toContainText('PAPER / SIMULATED');
  await expect(page.getByTestId('paper-ledger-cells')).toContainText('25 of 40 hits');
  await expect(page.getByTestId('paper-ledger-cells')).toContainText('Staged breakout');   // T-1473: the family id in words
  await expect(page.locator('[data-kpi="built"]')).toHaveAttribute('data-state', 'act');   // the LIVE scores are stale: last scores kept
  await page.getByRole('button', {name: 'Replay scores'}).click();
  await expect(page.getByTestId('paper-ledger-banner')).toContainText('REPLAY / SIMULATED');
  await expect(page.getByTestId('paper-ledger-cells')).toContainText('Breakout (replayed days)');   // T-1473
});

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-1021 / T-2447 Backtest page leads with the answer, the nightly results per family one click below at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    await mock(page, FAMILIES);
    await page.goto('/backtesting');
    const results = page.getByTestId('backtest-families');
    await expect(results.locator('[data-card="how"]')).toContainText('REPLAY');
    // T-2447: what does not work answers first; the family cards wait behind the details toggle
    await expect(results.locator('[data-card="sum-not"]')).toContainText('Staged breakout · CE: −₹439 per trade after costs');
    await expectInside(results.locator('[data-card="sum-works"]'), viewport(page), 'the answer is visible without scrolling', 'y');
    await expect(results.locator('[data-card="fam-STAGED_BREAKOUT-CE"]')).toHaveCount(0);
    await results.getByTestId('backtest-details-toggle').click();
    const staged = results.locator('[data-card="fam-STAGED_BREAKOUT-CE"]');
    await expect(staged).toContainText('Staged breakout');
    await expect(staged).toContainText('49,514');
    await expect(staged).toContainText('−₹439');
    await expect(staged).toContainText('56%');
    await expect(staged).toContainText('Lost money in testing');   // spec 6.7: never "Unproven" next to a loss
    await expect(results.locator('[data-card="fam-INTRADAY_BREAKDOWN-PE"]')).toContainText('Not tested');   // never 0
    await expectAtMostFraction(staged, viewport(page), 0.67, 'a family card is not a full-width band (R-108)');
  });
}

test('T-1021 an unreadable backtest cache says so instead of showing an empty table', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mock(page, {state: 'UNAVAILABLE', reason: 'no backtest cache at /data', families: [], freshness: {stale: true}});
  await page.goto('/backtesting');
  await expect(page.getByTestId('backtest-families')).toContainText('Backtest results unavailable: no backtest cache at /data');
});

test('T-1056 each family opens example wins and stops, each linked to the chart at its entry', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mock(page, FAMILIES);
  await page.goto('/backtesting?details=1');
  await expect(page.locator('[data-card="fam-STAGED_BREAKOUT-CE"]')).toContainText('1 wins · 1 stops');
  await page.locator('[data-card="fam-STAGED_BREAKOUT-CE"] .ui-card-title').click();   // the examples open in the drawer
  const ex = page.locator('.ui-drawer').getByTestId('backtest-examples');
  await expect(ex.locator('tr[data-kind="win"]')).toContainText('Target 1 before stop');
  await expect(ex.locator('tr[data-kind="loss"]')).toContainText('Stop first · stop');
  await expect(ex.locator('tr[data-kind="loss"]')).toContainText('−₹840');
  const loss = new URL((await ex.locator('tr[data-kind="loss"] a').getAttribute('href'))!, 'http://x').searchParams;
  expect([loss.get('symbol'), loss.get('entry'), loss.get('stop'), loss.get('t1')]).toEqual(['RELIANCE', '1400', '1388', '1424']);
  const win = new URL((await ex.locator('tr[data-kind="win"] a').getAttribute('href'))!, 'http://x').searchParams;
  expect([win.get('symbol'), win.get('entry')], 'option premiums are not drawn on the index chart').toEqual(['NIFTY', null]);
  await page.keyboard.press('Escape');
  await page.locator('[data-card="fam-INTRADAY_BREAKDOWN-PE"] .ui-card-title').click();
  await expect(page.locator('.ui-drawer')).toContainText('No example trades stored yet');
});

test('T-1063 after a version change the last results show, labelled as an older version (never an empty card)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mock(page, {...FAMILIES, state: 'OLDER_VERSION', shown_version: 'e19781d65813', config_version: 'f8383366eb58',
    older_note: 'These results were built for an older version of the rules or code; the rebuild for the current version runs right after a deploy outside market hours, else after the close.'});
  await page.goto('/backtesting?details=1');
  const results = page.getByTestId('backtest-families');
  await expect(results.locator('[data-card="version"]')).toContainText('OLDER VERSION');
  await expect(results.getByTestId('backtest-older')).toHaveText('Rules changed since the last run: rebuild not running yet (it runs after the close).');   // T-2079
  await expect(results.locator('[data-card="fam-STAGED_BREAKOUT-CE"]')).toContainText('49,514');
});
