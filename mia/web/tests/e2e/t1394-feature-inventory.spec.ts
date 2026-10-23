import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {AT, mockBackends} from './support/dashboard-fixtures';
import {BOARD_AI_ON, BOARD_AT, NEWS_BODY} from './support/ops-board-fixture';
import {NOW as TRADES_NOW, mockTrades} from './support/trades-fixtures';
import INVENTORY from './t1394-feature-inventory.json';

// T-1394 no-loss guard (owner 23 Oct 2026: "no existing feature should be removed"). Every entry of
// t1394-feature-inventory.json is a feature of today's app from docs/designs/T-1394-feature-inventory.md (ID = the
// inventory row). The one-layout redesign must keep this spec passing: when a feature moves, update its path / steps /
// selector in the JSON to the new place; never delete an entry without the owner's decision recorded in the inventory.
// SIMULATED data only (support/test.ts refuses anything unmocked); fixed clocks; 1366x768. The stand-alone Desk runs on
// the shared SIMULATED Desk fixture (tests/e2e/desk-fixture.cjs).
// Run: bash scripts/client-e2e.sh <built client dir> t1394-feature-inventory   (or PLAYWRIGHT_BASE_URL=... npx playwright test t1394-feature-inventory)

type Step = {click?: string; press?: string};
type Item = {id: string; sel: string; absent?: boolean};
type Entry = {page: string; path: string; mock?: 'board' | 'dashboard' | 'trades'; desk?: boolean; steps?: Step[]; url?: string; items: Item[]};

const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
// eslint-disable-next-line @typescript-eslint/no-require-imports
const desk = require(path.resolve(__dirname, '../../../../tests/e2e/desk-fixture.cjs')) as {createServer: () => {server: import('node:http').Server}; T0: number};

let deskBase = '';
let deskServer: import('node:http').Server | null = null;
test.beforeAll(async () => {
  if (!(INVENTORY.pages as Entry[]).some(e => e.desk)) return;
  const f = desk.createServer();
  await new Promise<void>(resolve => f.server.listen(0, '127.0.0.1', () => resolve()));
  deskServer = f.server;
  const address = f.server.address() as {port: number};
  deskBase = `http://127.0.0.1:${address.port}/`;
});
test.afterAll(async () => { await new Promise(resolve => deskServer ? deskServer.close(resolve) : resolve(null)); });

async function mockBoard(page: Page) {
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await page.route('**/api/operations/board*', route => route.fulfill(json(BOARD_AI_ON)));
  await page.route('**/api/news*', route => route.fulfill(json(NEWS_BODY)));
  await page.route('**/broker/kite/status*', route => route.fulfill(json({connected: true, hasCredentials: true})));
}

function locate(page: Page, sel: string) {
  return sel.startsWith('label=') ? page.getByLabel(sel.slice(6), {exact: true}) : page.locator(sel);
}

for (const entry of INVENTORY.pages as Entry[]) {
  test(`T-1394 inventory: ${entry.page} keeps ${entry.items.map(i => i.id).join(', ')}`, async ({page, context}) => {
    await page.setViewportSize({width: 1366, height: 768});
    if (entry.desk) {
      await context.route(`${deskBase}**`, route => route.continue());   // the SIMULATED Desk fixture, not a backend
      await page.clock.setFixedTime(new Date(desk.T0));
      await page.goto(`${deskBase}${entry.path}`);
      await expect(page.locator('#desk-v2')).toBeAttached({timeout: 30_000});
    } else {
      if (entry.mock === 'dashboard') { await page.clock.setFixedTime(new Date(AT)); await mockBackends(page); }
      else if (entry.mock === 'trades') { await page.clock.setFixedTime(TRADES_NOW); await mockTrades(page); }   // T-1402: Trades with SIMULATED trades
      else await mockBoard(page);
      await page.goto(entry.path);
      await expect(page.locator('[data-shell="app"]:not([data-local="unknown"])')).toBeAttached({timeout: 30_000});   // hydrated
    }
    for (const step of entry.steps ?? []) {
      if (step.click) {
        const target = locate(page, step.click).first();
        await expect(target).toBeVisible({timeout: 30_000});
        await target.click();
      }
      if (step.press) await page.keyboard.press(step.press);
    }
    if (entry.url) await expect(page).toHaveURL(new RegExp(`${entry.url.replace(/[?]/g, '\\?')}(\\?|#|$)`), {timeout: 30_000});
    let first = true;
    for (const item of entry.items) {
      if (item.absent) {
        await expect.soft(locate(page, item.sel), `${item.id} left its old home on ${entry.page}`).toHaveCount(0);
        continue;
      }
      await expect.soft(locate(page, item.sel).first(), `${item.id} (${item.sel}) is on ${entry.page}`).toBeAttached({timeout: first ? 30_000 : 10_000});
      first = false;
    }
  });
}
