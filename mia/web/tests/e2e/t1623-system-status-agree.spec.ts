import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import LIVE_BOARD from '../fixtures/t1623-board-live-24-oct.json';

// T-1623 (live 23 Oct, dataviz + design reviews): System › Health said three different things about one item.
// The Nightly jobs tile was red while the board's Jobs card said WARN; "Incidents today 9 · none need you" was amber
// although nothing needed the trader; the Overall tile said "1 part slow" without naming it. Now one status rule per
// item (components/system/system-screens.js): the tile and the cards read the same answer. SIMULATED board, nightly
// jobs and Kite status, fixed clock. Fails on the old page: jobs tile data-state "crit", incidents "act", Overall
// change "1 part slow" and no chip on the Nightly jobs card.
// FUNCTIONAL: the jobs tile, the Nightly jobs card and the Jobs service card all say WARN in amber; the incidents
// tile is red only while one needs you; Overall names the slow part. UX: the trader sees which part is slow and that
// handled incidents are information, without opening a drawer.
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const JOBS = ['backtest_run', 'fetch_history', 'paper_replay']
  .map((job, i) => ({job, module: `batch.${job}`, session: '2026-10-22', status: i === 2 ? 'FAILED' : 'SUCCESS', started_at: iso(30_000_000), finished_at: iso(29_000_000)}));
const BATCH = {observed_at: iso(20_000), alerts: [], jobs: JOBS,
  minute_history_data: {session: '2026-10-22', state: 'SYNCED', files_with_session: 235, files_total: 235},
  backtest_results: {state: 'CURRENT', stale: false}};

async function open(page: Page, needsHuman: number) {
  await page.setViewportSize({width: LAYOUT.viewports.laptop.w, height: LAYOUT.viewports.laptop.h});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  const board = {...BOARD_AI_ON, computed_at: iso(5_000),
    header: {...BOARD_AI_ON.header, incidents_today: {status: needsHuman ? 'FAULT' : 'WARN', count: 9, needs_human: needsHuman,
      latest: [{title: 'Insight data restarted (fixture)', at: iso(3_600_000), needs_human: Boolean(needsHuman)}]}}};
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/operations/board', route => route.fulfill(json(board)));
  await page.route('**/api/orchestrator/batch-health', route => route.fulfill(json(BATCH)));
  await page.goto('/system?view=services');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
}

test('T-1623 System › Health: the jobs tile and both job cards agree, handled incidents are not amber, Overall names the part', async ({page}) => {
  await open(page, 0);
  // jobs: one failed latest round -> the board's Jobs card says Warning (WARN); the tile and the Nightly jobs card say the same
  const tile = page.locator('[data-kpi="jobs"]');
  await expect(tile).toContainText('2 / 3');
  await expect(tile).toContainText('1 failed');
  await expect(tile).toHaveAttribute('data-state', 'act');
  // T-1809 / T-1895: both chips say the same plain word ("Warning"), never the raw WARN code
  const nightly = page.locator('[data-card="jobs"] .ui-chip');
  await expect(nightly).toHaveText('Warning');
  await expect(nightly).toHaveAttribute('data-tone', 'act');
  const service = page.locator('[data-card="svc-jobs"] .ui-chip').last();
  await expect(service).toHaveText('Warning');
  await expect(service).toHaveAttribute('data-tone', 'act');
  // incidents the watchdog handled: information, not a warning
  const incidents = page.locator('[data-kpi="incidents"]');
  await expect(incidents).toContainText('none need you');
  await expect(incidents).toHaveAttribute('data-state', 'info');
  // Overall names the slow part on the tile, and its drawer lists it
  const overall = page.locator('[data-kpi="overall"]');
  await expect(overall.locator('.ui-kpi-change')).toHaveText('Market data');
  await expect(overall).not.toContainText('part slow');
  await overall.click();
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('board-overall')).toContainText('Slow: Market data');
});

test('T-1623 an incident that needs you is red on the tile', async ({page}) => {
  await open(page, 1);
  const incidents = page.locator('[data-kpi="incidents"]');
  await expect(incidents).toContainText('1 needs you');
  await expect(incidents).toHaveAttribute('data-state', 'crit');
});

// Live 24 Oct (Saturday, production 387f5b60): the board's overall was FAULT because the Kite login had expired, every
// service card was OK, and the tile read "Fault · Market data" (a slowing card) while the Market data card said OK.
// The board below is the live answer (tests/fixtures/t1623-board-live-24-oct.json) with the server's new
// header.causes. Fails on the old page: the tile's change line named a slowing card and the drawer said "Slow: ...".
test('T-1623 live 24 Oct: a FAULT from the Kite login names the Kite login, not an OK card', async ({page}) => {
  await page.setViewportSize({width: LAYOUT.viewports.laptop.w, height: LAYOUT.viewports.laptop.h});
  await page.clock.setFixedTime(new Date('2026-10-24T01:03:20Z'));
  await mockShell(page);
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/operations/board', route => route.fulfill(json(LIVE_BOARD)));
  await page.route('**/api/orchestrator/batch-health', route => route.fulfill(json({...BATCH, observed_at: '2026-10-24T01:03:00Z'})));
  await page.goto('/system?view=services');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
  const overall = page.locator('[data-kpi="overall"]');
  await expect(overall).toContainText('Fault');
  await expect(overall.locator('.ui-kpi-change')).toHaveText('Kite login');
  // the card the old tile blamed says OK
  await expect(page.locator('[data-card="svc-market-data"] .ui-chip').last()).toHaveText('OK');
  await overall.click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await expect(drawer.getByTestId('board-overall')).toContainText('Fault: Kite login');
  await expect(drawer.getByTestId('board-overall-reason')).toHaveText('Kite login: Kite rejected the access token: log in again');
});
