import fs from 'node:fs';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {AT, mockBackends} from './support/dashboard-fixtures';
import {BOARD_AI_ON, BOARD_AT, NEWS_BODY} from './support/ops-board-fixture';
import {NOW as TRADES_NOW, mockTrades} from './support/trades-fixtures';
import INVENTORY from './t1394-feature-inventory.json';
import {type DeskFixture, openNew, readyNew, startDeskFixture} from './support/react-desk';

// T-1394 no-loss guard (owner 23 Oct 2026: "no existing feature should be removed"). Every entry of
// t1394-feature-inventory.json is a feature of today's app from docs/designs/T-1394-feature-inventory.md (ID = the
// inventory row). The one-layout redesign must keep this spec passing: when a feature moves, update its path / steps /
// selector in the JSON to the new place; never delete an entry without the owner's decision recorded in the inventory.
// SIMULATED data only (support/test.ts refuses anything unmocked); fixed clocks; 1366x768. The Desk entries ("desk": true)
// run on the React Desk at /orchestrator with the shared SIMULATED Desk fixture (tests/e2e/desk-fixture.cjs; T-1645: the old
// framed Desk is deleted). An item shown only in its own state ("provenBy") is proved by that spec, which must exist; a
// "retired" item says why it is gone (owner 24 Oct 2026: "everything old should be removed").
// Run: bash scripts/client-e2e.sh <built client dir> t1394-feature-inventory   (or PLAYWRIGHT_BASE_URL=... npx playwright test t1394-feature-inventory)

type Step = {click?: string; press?: string};
type Item = {id: string; sel?: string; absent?: boolean; provenBy?: string; retired?: string};
type Entry = {page: string; path: string; mock?: 'board' | 'dashboard' | 'trades'; desk?: boolean; steps?: Step[]; url?: string; items: Item[]};

const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
let desk: DeskFixture | null = null;
test.beforeAll(async () => { if ((INVENTORY.pages as Entry[]).some(e => e.desk)) desk = await startDeskFixture(); });
test.afterAll(async () => { if (desk) await desk.close(); });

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
  test(`T-1394 inventory: ${entry.page} keeps ${entry.items.map(i => i.id).join(', ')}`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    if (entry.desk) {
      await openNew(page, desk!);   // the React Desk at /orchestrator on the SIMULATED Desk fixture
      await readyNew(page);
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
      if (item.provenBy) {
        expect(fs.existsSync(path.join(__dirname, item.provenBy)), `${item.id} is proved by ${item.provenBy}`).toBe(true);
        continue;
      }
      if (item.absent) {
        await expect.soft(locate(page, item.sel as string), `${item.id} left its old home on ${entry.page}`).toHaveCount(0);
        continue;
      }
      await expect.soft(locate(page, item.sel as string).first(), `${item.id} (${item.sel}) is on ${entry.page}`).toBeAttached({timeout: first ? 30_000 : 10_000});
      first = false;
    }
  });
}
