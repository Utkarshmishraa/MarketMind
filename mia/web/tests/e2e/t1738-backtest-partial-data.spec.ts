import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-1738 (audit 24 Oct, docs/designs/backtest-data-freshness.md P1): the Backtest page said "current" with "Results
// through 23 Oct" from the run's finish time while the index 5-minute bars and the option ladder stopped at 22 Oct.
// The server now answers PARTIAL with one plain line. SIMULATED nightly results (REPLAY), fixed clock, behaviour only.
// Fails on the old page: the Results through KPI said "not current" with no word on which data is behind, and no card
// named the layers that stop at 22 Oct.
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const LINE = 'Fri 23 Oct for stock daily bars and stock 5-minute bars; index 5-minute bars and option prices only to Thu 22 Oct';
const fam = (family: string, side: string, rs: number) => ({family, side, trades: 900, expectancy_rs: rs, expectancy_ci: null, t1_rate: 0.5,
  from_session: '2016-10-21', to_session: '2026-10-22', certification: 'NOT_CERTIFIED', examples: {wins: [], losses: []}});
const FAMILIES = (freshness: object) => ({
  state: 'OK', config_version: 'e19781d65813', run: {run_id: 'r1', started_at: iso(10 * 3600_000), finished_at: iso(9 * 3600_000), status: 'COMPLETE'},
  freshness, basis: 'Modelled trades on the development sessions. Replay data, not live results.',
  families: [fam('INTRADAY_BREAKOUT', 'CE', -85), fam('STAGED_BREAKOUT', 'CE', 140)],
});
const PARTIAL = {state: 'PARTIAL', stale: true, covered_through: '2026-10-23', run_covered_through: '2026-10-23',
  message: `Backtest results are partial: ${LINE}.`, data_coverage: {newest_session: '2026-10-23', as_of_session: '2026-10-22', line: LINE}};
const CURRENT = {state: 'CURRENT', stale: false, covered_through: '2026-10-23', message: 'Backtest results are current (through Fri 23 Oct 2026).',
  data_coverage: {newest_session: '2026-10-23', as_of_session: '2026-10-23', line: null}};

async function open(page: Page, freshness: object) {
  await page.setViewportSize({width: LAYOUT.viewports.laptop.w, height: LAYOUT.viewports.laptop.h});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/orchestrator/backtest/families*', route => route.fulfill(json(FAMILIES(freshness))));
  await page.route(u => u.pathname.endsWith('/api/orchestrator/paper-ledger'), route => route.fulfill(json({status: 'OK', min_n: 30, cells: [], runs: []})));
  await page.goto('/backtesting');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
}

test('T-1738 Backtest: a layer behind the newest session is shown as partial data, with the layers named', async ({page}) => {
  await open(page, PARTIAL);
  const through = page.locator('[data-kpi="through"]');
  await expect(through).toContainText('23 Oct');
  await expect(through).toContainText('partial');
  await expect(through).not.toContainText(/\bcurrent\b/);
  await expect(through).toHaveAttribute('data-state', 'act');
  const card = page.locator('[data-card="data-dates"]');
  await expect(card).toBeVisible();
  await expect(card).toContainText('PARTIAL DATA');
  await expect(card.getByTestId('backtest-partial')).toHaveText(`Backtest results through 23 Oct are partial: ${LINE}.`);   // T-2079: the Desk's words too
});

test('T-1738 Backtest: every layer holding the newest session shows current and no partial-data card', async ({page}) => {
  await open(page, CURRENT);
  const through = page.locator('[data-kpi="through"]');
  await expect(through).toContainText('23 Oct');
  await expect(through).toContainText('current');
  await expect(through).toHaveAttribute('data-state', 'ok');
  await expect(page.locator('[data-card="data-dates"]')).toHaveCount(0);
});
