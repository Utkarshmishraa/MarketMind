import fs from 'node:fs';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {MORE_VIEWS, PAGES, mockOptions, mockSystem} from './support/sweep-pages';
import {SHELL_NOW} from './support/shell-fixtures';
import {AT as DASH_AT, mockBackends as mockDashboard} from './support/dashboard-fixtures';
import {NOW as TRADES_NOW, mockTrades} from './support/trades-fixtures';
import {NOW as OPTIONS_NOW} from '../market-insight-fixtures.js';
import {type DeskFixture, openNew, readyNew, startDeskFixture} from './support/react-desk';
import INVENTORY from './t1394-feature-inventory.json';

// T-1394 no-loss guard (owner 23 Oct 2026: "no existing feature should be removed"), brought back slim by T-2507 Y (lead,
// 31 Oct: the 30 Oct Playwright review marked it KEEP, but a4695626 deleted it and left the JSON without a reader). It
// walks t1394-feature-inventory.json: a present item's selector is on its page, an absent / retired item's selector is
// not, and an item shown only in its own state names the spec that proves it ("provenBy", which must exist). The page
// mocks are the sweep fixtures (support/sweep-pages.ts: the one list of pages and their SIMULATED mocks); the Desk
// entries ("desk": true) run on the shared SIMULATED Desk fixture. The JSON's shape is checked on every unit run
// (tests/t1394-feature-inventory.test.js).
// Part of the browser set (BROWSER_SET of playwright.config.ts, T-2307): the change gate runs it on every web change and
// the nightly full suite runs it too. An item proven by a unit test names it one folder up (../<name>.test.jsx).

type Step = {click?: string; press?: string};
type Item = {id: string; sel?: string; absent?: boolean; provenBy?: string; retired?: string};
type Entry = {page: string; path: string; mock?: 'board' | 'dashboard' | 'trades' | 'options'; desk?: boolean; steps?: Step[]; url?: string; items: Item[]};

const SWEEP = [...PAGES, ...MORE_VIEWS];

/** The entry's SIMULATED mocks and clock: its sweep page (same route), else the mock the entry names. The Dashboard's
 *  sweep page carries the pre-market plan (its NIFTY plan and phase cards need it); the bare dashboard mock has none. */
function mocksOf(entry: Entry): {when: Date | string | number; mock: (page: Page) => Promise<void>} {
  const swept = SWEEP.find(p => p.path === entry.path) || SWEEP.find(p => p.path.split('?')[0] === entry.path.split('?')[0]);
  if (entry.mock === 'dashboard') return SWEEP.find(p => p.path === entry.path) || {when: DASH_AT, mock: page => mockDashboard(page)};
  if (entry.mock === 'trades') return {when: TRADES_NOW, mock: page => mockTrades(page)};
  // T-2828: Options draws its cards (ladder, tools) only from answered reads (T-2562: a failed read is its error and Retry)
  if (entry.mock === 'options') return {when: OPTIONS_NOW, mock: page => mockOptions(page)};
  return swept || {when: SHELL_NOW, mock: mockSystem};
}

const locate = (page: Page, sel: string) => (sel.startsWith('label=') ? page.getByLabel(sel.slice(6), {exact: true}) : page.locator(sel));

let desk: DeskFixture | null = null;
test.beforeAll(async () => { if ((INVENTORY.pages as Entry[]).some(e => e.desk)) desk = await startDeskFixture(); });
test.afterAll(async () => { if (desk) await desk.close(); });

for (const entry of INVENTORY.pages as Entry[]) {
  test(`T-1394 inventory: ${entry.page} keeps ${entry.items.map(i => i.id).join(', ')}`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    if (entry.desk) {
      await openNew(page, desk!);
      await readyNew(page);
    } else {
      const {when, mock} = mocksOf(entry);
      await page.clock.setFixedTime(new Date(when));
      await mock(page);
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
        expect.soft(fs.existsSync(path.join(__dirname, item.provenBy)), `${item.id} is proved by ${item.provenBy}`).toBe(true);
        continue;
      }
      if (item.absent) {
        await expect.soft(locate(page, item.sel as string), `${item.id} left its old home on ${entry.page}`).toHaveCount(0);
        continue;
      }
      await expect.soft(locate(page, item.sel as string).first(), `${item.id} (${item.sel}) is on ${entry.page}`)
        .toBeAttached({timeout: first ? 30_000 : 10_000});
      first = false;
    }
  });
}
