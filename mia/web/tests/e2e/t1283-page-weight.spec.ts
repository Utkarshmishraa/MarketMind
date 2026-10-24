import {test, expect, type Page} from './support/test';
import {mockBackends, AT} from './support/dashboard-fixtures';
import * as F from '../market-insight-fixtures.js';
import {leanItem, searchText} from '../../lib/dev-board-view.js';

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
