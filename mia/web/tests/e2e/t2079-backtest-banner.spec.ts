// T-2079 (live 29 Oct 03:20): the Desk said "⚠ Backtest results from 28 Oct · not current" with no reason while 28 Oct
// was the last session; the Backtest page said "older rules". Behaviour: both say exactly what is true, in one wording
// (lib/ui-core/backtest-status.js): current (no Desk line), rules changed with the rebuild's finish time, partial with
// which series. SIMULATED verdicts (orchestrator/backtest_freshness.py shapes), fixed clock.
import {test, expect, type Page} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

const base = {covered_through: '2026-10-28', expected_session: '2026-10-27', message: 'SIMULATED verdict'};
const SHORT = ['COROMANDEL', 'CUB', 'DATAPATTNS', 'KARURVYSYA', 'NAVINFLUOR', 'RESPONIND', 'SYRMA'];
const MINOR = {...base, state: 'PARTIAL', stale: false, partial_series: {symbols: SHORT, count: 7, layers: ['stock 5-minute bars'], minor: true},
  rules: {state: 'CURRENT'}};
const eta = new Date(SHELL_NOW.getTime() + 40 * 60_000);
const hhmm = new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).format(eta);
const RULES = {...MINOR, rules: {state: 'CHANGED', finished_at: '2026-10-28T11:33:52+00:00',
  rebuild: {started_at: SHELL_NOW.toISOString(), done: 50, total: 200, eta: eta.toISOString()}}};

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });

async function deskWith(page: Page, verdict: object) {
  await openNew(page, fx, {override: async u => {
    if (!u.pathname.endsWith('/desk/day-policy')) return undefined;
    const body = await (await fetch(`${fx.base}/api/orchestrator/desk/day-policy`)).json();
    return {...body, backtest_results: verdict};
  }});
  await readyNew(page);
}

test('T-2079 Desk: current says nothing; rules changed says so with the rebuild finish time', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await deskWith(page, MINOR);
  await expect(page.getByTestId('desk-state-backtest')).toHaveCount(0);   // old: "Backtest results from 28 Oct · not current"
  await deskWith(page, RULES);
  await expect(page.getByTestId('desk-state-backtest')).toHaveText(`⚠ Rules changed since the last run (28 Oct): rebuild running, done ~${hhmm}`);
  noFramedDeskPaths(fx);
});

const fam = (family: string, side: string, rs: number) => ({family, side, trades: 900, expectancy_rs: rs, expectancy_ci: null, t1_rate: 0.5,
  from_session: '2016-10-21', to_session: '2026-10-28', certification: 'NOT_CERTIFIED', examples: {wins: [], losses: []}});

for (const size of [{width: 1366, height: 768}, {width: 384, height: 800}]) {
  test(`T-2079 Backtest page: the same words at ${size.width}x${size.height}`, async ({page}) => {
    await page.setViewportSize(size);
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
    await page.route('**/api/orchestrator/backtest/families*', route => route.fulfill(json({state: 'OLDER_VERSION', config_version: 'b7a6', shown_version: '42c7',
      older_note: 'These results were built for an older version of the rules or code.', freshness: RULES, basis: 'Replay data, not live results.',
      run: {run_id: 'r1', started_at: '2026-10-28T11:33:51+00:00', finished_at: '2026-10-28T11:33:52+00:00', status: 'COMPLETE'},
      families: [fam('STAGED_BREAKOUT', 'CE', 140)]})));
    await page.route(u => u.pathname.endsWith('/api/orchestrator/paper-ledger'), route => route.fulfill(json({status: 'OK', min_n: 30, cells: [], runs: []})));
    await page.goto('/backtesting');
    const through = page.locator('[data-kpi="through"]');
    await expect(through).toContainText('rules changed');
    await expect(through).not.toContainText('older rules');
    await expect(page.getByTestId('backtest-older')).toHaveText(`Rules changed since the last run (28 Oct): rebuild running, done ~${hhmm}.`);
  });
}
