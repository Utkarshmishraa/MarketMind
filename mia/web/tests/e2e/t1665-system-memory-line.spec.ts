import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';

// T-1665 (owner 24 Oct 2026: memory throttling): the host watchdog's dev memory guard publishes one plain line (free
// memory, whether new test runs are held); System > Health shows it under the Watchdog line in the Overall drawer, and
// shows nothing when an older watchdog publishes no line.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const HELD = 'Memory low: 17% free. New test runs wait until it is above 30%; the WSL cache was cleared at 10:12.';

async function mockBoard(page: Page, memory: string | null) {
  const app = new URL(BASE_URL).origin;
  const board = {...BOARD_AI_ON, header: {...BOARD_AI_ON.header, watchdog: {...BOARD_AI_ON.header.watchdog, memory}}};
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && (!url.pathname.startsWith('/api/') || url.pathname === '/api/shell/context')) return route.continue();
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill(json(board));
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasCredentials: true}));
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({observed_at: BOARD_AT, alerts: [], jobs: []}));
    return route.fulfill(json({schema: 'SIMULATED', observed_at: BOARD_AT, items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

test('T-1665 System > Health shows the memory guard line under the Watchdog', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mockBoard(page, HELD);
  await page.goto('/system?view=services');
  await page.locator('[data-kpi="overall"]').click();
  await expect(page.getByTestId('board-watchdog')).toContainText('checked 40 s ago');
  await expect(page.getByTestId('board-memory')).toHaveText(HELD);
  // T-1801: the verdict in words (old: "Watchdog: OK", the board's code); the code stays in data-state
  await expect(page.getByTestId('board-watchdog')).toContainText('Watchdog: checking every service · checked 40 s ago');
  await expect(page.getByTestId('board-watchdog')).toHaveAttribute('data-state', 'OK');
});

test('T-1665 no memory line when the watchdog publishes none', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mockBoard(page, null);
  await page.goto('/system?view=services');
  await page.locator('[data-kpi="overall"]').click();
  await expect(page.getByTestId('board-watchdog')).toBeVisible();
  await expect(page.getByTestId('board-memory')).toHaveCount(0);
});
