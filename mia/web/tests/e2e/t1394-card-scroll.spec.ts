import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {mockTrades} from './support/trades-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import * as F from '../market-insight-fixtures.js';
import {afterLayoutPaint} from './support/layout-relations';

// Owner 23 Oct 2026 (live, :3300 at 1707x898): "few UI cards on the center parts have a scrollbar, and small cards have a
// scrollbar despite having space - not looking good". The rule under test (CardGrid + lib/ui-core/layout-cards.js): a
// card grows into free room in its column before it ever shows a scrollbar, so no card scrolls while the room below it in
// its column (empty cells, down to the next card or the grid's end) is at least as large as the content it hides.
// SIMULATED fixtures, fixed clock; four pages at three screen sizes. A card that is full-column and still too long (a
// long list: heatmap, OI ladder, liquidity table) may scroll; a short card with a few lines may not.
const SIZES = [[1366, 768], [1707, 898], [1920, 1080]] as const;
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const iso = (agoMs: number) => new Date(SHELL_NOW.getTime() - agoMs).toISOString();

/**
 * Cards with a scrollbar although the room below them in their column would show everything they hide. Room = the empty
 * gap down to the next card or the grid's end, plus the unused space of the cards below it (a tall card with three lines
 * could give rows to the card above; the layout must move them, not scroll the short one). Unused space counts only when
 * it is at least 40 px: a card's own breathing room is not room to give.
 */
async function wasted(page: Page) {
  return page.evaluate(() => {
    const grid = document.querySelector('.ui-grid') as HTMLElement;
    const gridBottom = grid.getBoundingClientRect().bottom;
    const cards = Array.from(grid.querySelectorAll<HTMLElement>('article.ui-card[data-card]')).map((el) => ({el, r: el.getBoundingClientRect()}));
    const out: string[] = [];
    const seen: string[] = [];
    for (const {el, r} of cards) {
      const body = el.querySelector<HTMLElement>('.ui-card-body');
      if (!body) continue;
      const hidden = body.scrollHeight - body.clientHeight;
      seen.push(`${el.dataset.card}:${Math.round(r.height)}${hidden > 1 ? `+${hidden}` : ''}`);
      if (hidden <= 1) continue;
      let limit = gridBottom;
      const below = cards.filter((o) => o.el !== el && o.r.top >= r.bottom - 1 && o.r.left < r.right - 1 && r.left < o.r.right - 1);
      for (const o of below) limit = Math.min(limit, o.r.top);
      let free = Math.max(0, limit - r.bottom - 8);
      for (const o of below) {
        const b = o.el.querySelector<HTMLElement>('.ui-card-body');
        if (!b || b.scrollHeight > b.clientHeight + 1) continue;
        const kids = Array.from(b.children) as HTMLElement[];
        const natural = kids.length ? Math.max(...kids.map((k) => k.getBoundingClientRect().bottom)) - b.getBoundingClientRect().top + 8 : 0;
        const slack = b.clientHeight - natural;
        if (slack >= 40) free += slack;
      }
      if (free + 1 >= hidden) out.push(`${el.dataset.card} h${Math.round(r.height)} hides ${hidden}px with ${Math.round(free)}px free below`);
    }
    return {out, seen};
  });
}

async function check(page: Page, w: number, h: number, label: string) {
  await expect(page.locator('.ui-grid article.ui-card').first()).toBeVisible({timeout: 40_000});
  await afterLayoutPaint(page);   // the measuring pass and the re-pack settle in two animation frames
  const res = await wasted(page);
  console.log(`${label} ${w}x${h}: ${res.seen.join(' ')}`);
  expect(res.out, `${label} at ${w}x${h}; cards: ${res.seen.join(' ')}`).toEqual([]);
}

async function mockOptions(page: Page) {
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
}

for (const [w, h] of SIZES) {
  test(`T-1394 Dashboard at ${w}x${h}: no card scrolls while room below it would show its content`, async ({page}) => {
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
    await page.route('**/api/news*', r => r.fulfill(json({fetchedAt: AT, items: []})));
    await page.setViewportSize({width: w, height: h});
    await page.goto('/dashboard');
    await check(page, w, h, 'Dashboard');
  });

  test(`T-1394 Trades at ${w}x${h}: no card scrolls while room below it would show its content`, async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await mockTrades(page);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/personal-trades');
    await check(page, w, h, 'Trades');
  });

  test(`T-1394 Options at ${w}x${h}: no card scrolls while room below it would show its content`, async ({page}) => {
    await page.clock.install({time: new Date(F.NOW)});
    await mockOptions(page);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/market-insight');
    await check(page, w, h, 'Options');
  });

  test(`T-1394 System at ${w}x${h}: no card scrolls while room below it would show its content`, async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.route('**/api/operations/board', r => r.fulfill(json({...BOARD_AI_ON, computed_at: iso(5_000)})));
    await page.route('**/api/orchestrator/batch-health', r => r.fulfill(json({observed_at: iso(20_000), alerts: [], jobs: [],
      minute_history_data: {session: '2026-10-22', state: 'SYNCED', files_with_session: 235, files_total: 235}, backtest_results: {state: 'CURRENT', stale: false}})));
    await page.setViewportSize({width: w, height: h});
    await page.goto('/system');
    await check(page, w, h, 'System');
  });
}
