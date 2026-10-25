import {test, expect, type Page} from './support/test';
import {mockBackends, AT} from './support/dashboard-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import {POSITIONS, TRADES} from './support/trades-fixtures';
import * as F from '../market-insight-fixtures.js';
import {leanItem, searchText} from '../../lib/dev-board-view.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {AT as CHART_AT, IDEAS as CHART_IDEAS, POSITIONS as CHART_POSITIONS, iso as chartIso, mockBackends as mockChartBackends, mockDeskList} from './support/chart-fixtures';

// T-1283 (pages over the first-load budget, live 24 Oct: Development 778 KB, Options 601 KB in their first 10 s).
// Behaviour on SIMULATED data with a fixed clock; no screenshots. Fails on the old app:
// (1) Development read the whole board (1.7 MB, each ticket's details included) from /mia-backend/server/development/board
//     and searched the details in the browser; now it reads the lean board (/api/development/board), reads a ticket's
//     details only when its drawer opens (?ticket=) and searches them through the board read (?q=);
// (2) Options read the option chain, smart money and the rule decision every 5 s (each twice in the first 10 s); now on
//     the OI read's 15 s cadence.

const NOW = new Date('2026-10-24T12:00:00+05:30');
const t = (id: string, state: string, title: string, extra: Record<string, unknown> = {}) => ({id, state, title, category: 'TASK', owner: 'Claude',
  reviewer: 'Codex', priority: 'P1', section: 'SIMULATED board', reported_status: state, scope: '', dates: {}, ...extra});
const ITEMS = [
  t('T-9201', 'IN PROGRESS', 'Charts open faster', {reported_status: 'IN PROGRESS 24 Oct', scope: 'SIMULATED: candle cache of the charts'}),
  t('T-9202', 'IN REVIEW', 'Delete the old copies', {reported_status: 'IN REVIEW 23 Oct', scope: 'SIMULATED: the duplicate news rows are removed'}),
  t('T-9203', 'TODO', 'Decide: the paper spread', {owner: 'User', scope: 'Raised 23 Oct. Recommend: raise it to the measured value'}),
];

async function openDevelopment(page: Page) {
  const reads: string[] = [];
  await page.clock.setFixedTime(NOW);
  await page.route('**/mia-backend/server/development/board', route => { reads.push('full board (old read)'); return route.fulfill({status: 404, json: {detail: 'retired read'}}); });
  await page.route('**/api/development/board*', route => {
    const u = new URL(route.request().url());
    reads.push(u.search || 'board');
    const ticket = u.searchParams.get('ticket'), q = u.searchParams.get('q');
    if (ticket !== null) return route.fulfill({json: {item: ITEMS.find(r => r.id === ticket)}});
    if (q !== null) return route.fulfill({json: {q, ids: ITEMS.filter(r => searchText(r).includes(q.toLowerCase())).map(r => r.id)}});
    return route.fulfill({json: {items: ITEMS.map(r => leanItem(r, NOW.getTime())), lean: true, source: 'SIMULATED board', updated_at: '2026-10-24T06:00:00Z'}});
  });
  await page.goto('/development');
  const root = page.locator('main[data-development-board]');
  await expect(root.locator('[data-panel="waiting"] [data-ticket="T-9203"]')).toContainText('Recommended: Raise it to the measured value');
  return {root, reads};
}

test('T-1283 Development: one lean board read on load; a ticket\'s details only when its drawer opens', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const {root, reads} = await openDevelopment(page);
  expect(reads, 'one lean board read on load, no details, no old full read').toEqual(['board']);
  // the details decided the area (Charts) although the lean row has none
  await expect(root.locator('[data-panel="building"] [data-ticket="T-9201"]')).toContainText('Charts');
  await root.locator('[data-panel="building"]').getByRole('button', {name: 'Charts open faster'}).click();
  const scope = page.getByRole('dialog').getByTestId('dev-task-scope');
  await expect(scope).toHaveText('SIMULATED: candle cache of the charts');
  expect(reads.filter(r => r.startsWith('?ticket='))).toEqual(['?ticket=T-9201']);
});

test('T-1283 Development: the search finds a ticket by words only its details hold', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const {root, reads} = await openDevelopment(page);
  await root.getByRole('tab', {name: 'All tickets'}).click();
  const list = root.getByTestId('dev-list');
  await expect(list.locator('[data-ticket]')).toHaveCount(3);
  await list.getByLabel('Search tasks').fill('news rows');
  await expect(list.locator('[data-ticket]')).toHaveCount(1);
  await expect(list.locator('[data-ticket="T-9202"]')).toContainText('Delete the old copies');
  expect(reads).toContain('?q=news%20rows');
  await list.getByLabel('Search tasks').fill('');
  await expect(list.locator('[data-ticket]')).toHaveCount(3);
});

test('T-1283 Options: the option chain, smart money and rule decision are read once per 15 s, not every 5 s', async ({page}) => {
  await page.clock.install({time: new Date(AT)});
  await mockBackends(page);
  const insight: Record<string, unknown> = {'context': F.CONTEXT_CONFIG, 'market/session': F.OPEN, 'oi/analytics/NIFTY': F.OI,
    'signals/atm-signals': F.ATM, 'signals/smart-money/NIFTY': F.SMART_MONEY, 'signals/decision/NIFTY': F.DECISION,
    'market/option-chain/NIFTY': F.CHAIN, 'confluence/NIFTY': F.CONFLUENCE};
  const reads = new Map<string, number>();
  await page.route('**/api/market-insight/**', route => {
    const key = new URL(route.request().url()).pathname.split('/api/market-insight/')[1];
    reads.set(key, (reads.get(key) || 0) + 1);
    return route.fulfill({json: insight[key] || {status: 'SIMULATED', items: [], dates: []}});
  });
  await page.goto('/market-insight');
  const LATER = ['market/option-chain/NIFTY', 'signals/smart-money/NIFTY', 'signals/decision/NIFTY'];
  await expect.poll(() => LATER.every(k => (reads.get(k) || 0) >= 1), {timeout: 30_000}).toBe(true);
  const first = Object.fromEntries(LATER.map(k => [k, reads.get(k)]));
  await page.clock.runFor(11_000);   // the old 5 s cadence read each twice more in this time
  expect(Object.fromEntries(LATER.map(k => [k, reads.get(k)])), 'no re-read within 11 s').toEqual(first);
  await page.clock.runFor(5_000);    // past 15 s: the poll still runs
  await expect.poll(() => LATER.every(k => (reads.get(k) || 0) > (first[k] || 0))).toBe(true);
});

test('T-1283 Personal trades: the selected trade file loads when opened', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await mockBackends(page);
  await page.route('**/api/operations/board', route => route.fulfill({json: BOARD_AI_ON}));
  await page.route('**/api/tracker/personal/positions*', route => route.fulfill({json: POSITIONS}));
  await page.route('**/api/tracker/personal/trades*', route => route.fulfill({json: TRADES}));
  await page.route('**/api/tracker/personal/prices*', route => route.fulfill({json: {items: [], quote: {state: 'LIVE', label: 'live (simulated)'}}}));
  await page.goto('/personal-trades');
  await expect(page.getByRole('button', {name: 'Open selected trade details'})).toBeVisible();
  await expect(page.locator('[data-chart-link="true"]')).toHaveCount(0);
  await page.getByRole('button', {name: 'Open selected trade details'}).click();
  await expect(page.locator('[data-chart-link="true"]')).toBeVisible();
  await expect(page.getByRole('button', {name: 'Open selected trade details'})).toHaveCount(0);
});

// T-1697 (every page paid the shared shell: ~176 KB JS, 40 KB CSS and its reads). Fails on the old app: (1) every page
// loaded one merged stylesheet with the Development board's, System's, Options' and Backtest's styles (Next's CSS
// chunking); (2) the System pill read the whole operations board on every page.
test('T-1697 a page loads its own styles only, and the System pill reads the lean board view', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  const css: string[] = [];
  const reads: string[] = [];
  page.on('response', async resp => {
    if (resp.request().resourceType() === 'stylesheet') css.push(await resp.text().catch(() => ''));
  });
  page.on('request', req => { const u = new URL(req.url()); if (u.pathname.startsWith('/api/') || u.pathname.startsWith('/mia-backend/')) reads.push(u.pathname); });
  await mockShell(page);
  await page.route('**/api/news*', route => route.fulfill({json: {fetchedAt: SHELL_NOW.toISOString(), items: [], total: 0, page: {hasMore: false}}}));
  await page.goto('/backtesting');
  const pill = page.getByTestId('market-panel').locator('[data-chip="system"]');
  await expect(pill).toHaveText('OK');   // from GET /api/shell/health (shell fixture: the lean view of an OK board)
  await expect.poll(() => css.some(text => /\.Shell_root__/.test(text)), {message: 'the shell styles load'}).toBe(true);
  // (Backtest's own Paper tab styles, PaperLedger_, belong here)
  for (const other of ['DevelopmentBoard_', 'Session_', 'MarketInsight_', 'MorningBrief_', 'WorkspaceOperations_']) {
    expect(css.filter(text => text.includes(`.${other}`)), `no ${other} styles on Backtest`).toEqual([]);
  }
  expect(reads).toContain('/api/shell/health');
  expect(reads.filter(p => p.endsWith('/api/operations/board')), 'the full board is not read by the shell').toEqual([]);
});

// T-1698 (live 24 Oct: Charts 651 KB in its first 10 s, 112 KB of it GET /inbox?limit=200 for the folded Finished lane):
// today's decided entries are read when the Finished lane is opened, not on load. Fails on the old app (read on load).
test('T-1698 Charts reads the Desk history only when the Finished lane is opened', async ({page}) => {
  await page.clock.setFixedTime(new Date(CHART_AT));
  await mockChartBackends(page);
  await mockDeskList(page, {positions: CHART_POSITIONS, ideas: CHART_IDEAS});
  const inboxReads: string[] = [];
  const decided = {event_id: 'E-D1', status: 'LAPSED', category: 'OPTION_IDEA', segment: 'FNO', title: 'TCS', received_at: chartIso('10:50:00'),
    event_at: chartIso('10:50:00'), decided_at: chartIso('11:00:00'), decision_note: 'SIMULATED: approval window passed',
    payload: {idea_id: 'I-DONE', event_type: 'ACTIVATED', symbol: 'TCS', contract: {tradingsymbol: 'TCS26OCT4000CE', exchange: 'NFO'}}};
  await page.route('**/api/orchestrator/inbox*', route => { inboxReads.push(route.request().url()); return route.fulfill({json: {items: [decided]}}); });
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  const rail = page.locator('nav[aria-label="Symbols"]');
  const finished = rail.locator('details[data-rail="desk-done"]');
  await expect(rail.locator('details[data-rail="desk-decide"] button').filter({hasText: 'NIFTY 13th w OCT 25200 CE'}).first()).toBeAttached({timeout: 30_000});
  await expect(finished).toHaveAttribute('data-pending', 'true');
  await expect(finished.locator(':scope > summary')).toContainText('0+');   // not a final count before the read
  expect(inboxReads, 'no history read on load').toEqual([]);
  await finished.locator(':scope > summary').click();
  await expect(finished.locator('button').filter({hasText: 'TCS'})).toBeVisible();
  await expect(finished).not.toHaveAttribute('data-pending', 'true');
  await expect(finished.locator(':scope > summary')).toContainText(/1$/);   // the final count (the title may add "· newest HH:MM")
  await expect(finished.locator(':scope > summary')).not.toContainText('+');
  expect(inboxReads).toHaveLength(1);
  expect(inboxReads[0]).toContain('/api/orchestrator/inbox?mode=live&limit=200');   // the Desk's own URL (one cache entry)
});
