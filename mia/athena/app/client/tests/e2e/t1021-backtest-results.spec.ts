import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

// T-1021 (owner 18 Oct): "we are doing so much back testing and yet the back testing page looks dead empty". The page
// now leads with the nightly run per idea family (fixture figures, replay-labelled; unknown never shown as 0).
const FIXED_NOW = new Date('2026-10-19T09:00:00+05:30');
const FAMILIES = {
  state: 'OK', config_version: 'e19781d65813',
  run: {run_id: 'r1', started_at: '2026-10-17T19:31:00Z', finished_at: '2026-10-17T19:50:00Z', status: 'COMPLETE'},
  freshness: {state: 'CURRENT', stale: false},
  basis: 'Modelled trades on the development sessions (the gate\'s basis), expectancy in net rupees per trade after modelled costs; certification = first holdout verdict. Replay data, not live results.',
  families: [
    {family: 'STAGED_BREAKOUT', side: 'CE', trades: 49514, expectancy_rs: -438.7, t1_rate: 0.5622, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED'},
    {family: 'INTRADAY_BREAKDOWN', side: 'PE', trades: 0, expectancy_rs: null, t1_rate: null, from_session: null, to_session: null, certification: 'NOT_CERTIFIED'},
  ],
};

async function mock(page: import('@playwright/test').Page, families: unknown) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/api/orchestrator/backtest/families')) return route.fulfill({json: families});
    if (url.pathname.includes('/api/backtest/runs')) return route.fulfill({json: {runs: []}});
    return route.fulfill({status: 503, json: {detail: 'not mocked'}});
  });
}

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-1021 Backtest page leads with the nightly results per family at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    await mock(page, FAMILIES);
    await page.goto('/backtesting');
    const card = page.getByTestId('backtest-families');
    await expect(card.getByRole('heading', {name: 'Nightly backtest results'})).toBeVisible();
    await expect(card.getByText('REPLAY', {exact: true})).toBeVisible();
    const staged = card.locator('tr[data-family="STAGED_BREAKOUT"]');
    await expect(staged).toContainText('Staged breakout');
    await expect(staged).toContainText('49,514');
    await expect(staged).toContainText('−₹439');
    await expect(staged).toContainText('56%');
    await expect(staged).toContainText('Unproven');
    await expect(card.locator('tr[data-family="INTRADAY_BREAKDOWN"]')).toContainText('unknown');   // never 0
    const box = await card.boundingBox();
    const viewport = page.viewportSize()!;
    expect(box!.y + box!.height, 'the results card is visible without scrolling').toBeLessThanOrEqual(viewport.height);
    expect(box!.width / viewport.width, 'the card is not a full-width band (R-108)').toBeLessThanOrEqual(0.67);
  });
}

test('T-1021 an unreadable backtest cache says so instead of showing an empty table', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mock(page, {state: 'UNAVAILABLE', reason: 'no backtest cache at /data', families: [], freshness: {stale: true}});
  await page.goto('/backtesting');
  await expect(page.getByTestId('backtest-families')).toContainText('Backtest results unavailable: no backtest cache at /data');
});
