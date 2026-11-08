import {test, expect, type Locator, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {NOW, mockTrades} from './support/trades-fixtures';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import * as F from '../market-insight-fixtures.js';

// Live finding on production f314c097 (23 Oct 2026): text cut off on six pages: the Trades figures (owner 8 Nov 2026: the
// rebuilt page's row, trade file and check against Kite), the Options Near-price signals drawer line, the Backtest example-trades table, the
// News pinned-story dates, the AI GPU name and the System KPI values at 851 px ("S.", "0.."). Each now wraps or says less
// in words; a number is never cut. SIMULATED payloads, fixed clock, the owner's screen sizes (1366 and 851 px wide).
// FUNCTIONAL: the words and figures are there. UX: nothing in view is clipped (no hidden column, no ellipsis on a figure).
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

/** Elements under `root` whose own text is cut: wider than their box in a clipping box, or a table wider than its wrapper. */
async function cutTexts(root: Locator) {
  return root.evaluate(el => {
    const cut: string[] = [];
    for (const e of [el, ...el.querySelectorAll<HTMLElement>('*')] as HTMLElement[]) {
      if (!e.getClientRects().length || !(e.innerText || '').trim()) continue;
      const cs = getComputedStyle(e);
      if (cs.overflowX !== 'visible' && e.scrollWidth > e.clientWidth + 1) cut.push(`${e.tagName}: "${e.innerText.replace(/\s+/g, ' ').slice(0, 60)}" ${e.scrollWidth}>${e.clientWidth}`);
    }
    return cut;
  });
}

// ── Trades (owner 8 Nov 2026 rebuild): the trade file and the check against Kite never cut a figure ─────────────────────
test('Trades: the open row, its trade file and the check against Kite never cut a figure at 1366 and 851 px', async ({page}) => {
  await mockTrades(page);
  for (const w of [1366, 851]) {
    await page.clock.setFixedTime(NOW);
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/personal-trades');
    const row = page.getByTestId('open-row').first();
    await expect(row).toBeVisible({timeout: 40_000});
    const kite = page.getByTestId('kite-check');
    await kite.scrollIntoViewIfNeeded();
    for (const [what, el] of [['row', row], ['file', page.getByTestId('open-file')], ['kite', kite]] as const) {
      expect(await cutTexts(el), `${what} at ${w}`).toEqual([]);
    }
  }
});

// ── Options: the Near-price signals drawer line (T-2507: was Near-the-money) ────────────────────────────────────────────────────────────────────────────
test('Options: the Near-price signals drawer explanation wraps instead of being cut', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-data/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-data/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-data/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-data/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-data/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-data/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.locator('[data-card="signals"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await expect(drawer).toBeVisible();
  expect(await cutTexts(drawer.locator('.ui-drawer-body'))).toEqual([]);
});

// ── Backtest: the example trades of a family (its drawer) ─────────────────────────────────────────────────────────────
test('Backtest: example-trades table fits inside the drawer at 1366 and 851 px', async ({page}) => {
  const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
  const ex = {wins: [{rank: 0, symbol: 'NIFTY', contract: 'NIFTY26OCT25200CE', entry_at: '2026-10-01T10:15:00+05:30', entry: 120, stop: 108, t1: 140, outcome: 'T1_BEFORE_STOP', net_rupees: 1210}],
    losses: [{rank: 0, symbol: 'BAJAJ-AUTO', contract: 'BAJAJ-AUTO26OCT9000PE', entry_at: '2026-09-30T11:00:00+05:30', entry: 1400.55, stop: 1388.25, t1: 1424.8, outcome: 'STOP_FIRST', exit_reason: 'STOP', net_rupees: -12840}]};
  const fam = {family: 'INTRADAY_BREAKDOWN', side: 'PE', trades: 46635, expectancy_rs: -390, t1_rate: 0.45, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED', examples: ex};
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/ideas/backtest/families*', route => route.fulfill(json({state: 'OK', config_version: 'e19781d65813',
    run: {run_id: 'r1', started_at: iso(16 * 3600_000), finished_at: iso(15 * 3600_000), status: 'COMPLETE'},
    freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21', message: 'current'}, basis: 'Replay data, not live results.', families: [fam]})));
  for (const w of [1366, 851]) {
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/backtesting');
    await page.getByTestId('backtest-family-row').filter({hasText: /breakdown/i}).first().click({timeout: 40_000});   // T-2491: a row opens the family card
    const table = page.locator('.ui-drawer[data-open="true"]').getByTestId('backtest-examples');
    await expect(table).toBeVisible();
    const fit = await table.evaluate(t => {
      const wrap = t.parentElement!;
      return {hidden: wrap.scrollWidth - wrap.clientWidth, last: Math.round(t.querySelector('thead th:last-child')!.getBoundingClientRect().right), right: Math.round(wrap.getBoundingClientRect().right)};
    });
    expect(fit.hidden, `no column behind a sideways scroll at ${w}`).toBeLessThanOrEqual(1);
    expect(fit.last, `the Chart column is in view at ${w}`).toBeLessThanOrEqual(fit.right);
    await page.keyboard.press('Escape');
  }
});

// ── News: the time of each symbol row (T-2490: stories grouped by symbol; was the pinned stories) ───────────────────────
test('News: every symbol row shows its whole time, even with chips beside the move', async ({page}) => {
  const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
  const story = (id: string, msAgo: number, tickers: string[]) => ({id, title: `India story ${id} with a fairly long headline (fixture)`, url: `https://publisher.test/${id}`,
    source: 'Google News RSS | The Economic Times', publishedAt: iso(msAgo), region: 'IN', tickers, verification: {sourceCount: 2},
    indiaImpact: [{channel: 'Rates / currency / capital flows', interpretation: 'fixture'}]});
  const feed = {items: [story('a', 20 * 60_000, ['RELIANCE', 'HDFCBANK', 'ICICIBANK', 'BAJAJ-AUTO']), story('b', 26 * 3600_000, ['TATAMOTORS', 'ADANIPORTS', 'SBIN']),
    story('c', 40 * 60_000, ['INFY'])], total: 3, page: {hasMore: false, nextOffset: null},
    ingestion: {sourceCount: 4, activeSources: 7, sourcesCompleted: 7, refreshing: false}, fetchedAt: iso(60_000)};
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/ideas/operations/board', route => route.fulfill(json(BOARD_AI_ON)));
  await page.route(u => /\/api\/broker\/news$/.test(u.pathname), route => route.fulfill(json(feed)));
  for (const w of [1366, 851]) {
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/news');
    const rows = page.locator('[data-testid="news-symbol-row"]');
    await expect(rows.first()).toBeVisible({timeout: 40_000});
    for (const row of await rows.all()) {
      const fit = await row.evaluate(r => {
        const t = r.querySelector('time')!.getBoundingClientRect(), box = r.getBoundingClientRect();
        return {timeRight: Math.round(t.right), rowRight: Math.round(box.right), width: Math.round(t.width)};
      });
      expect(fit.width, `date column has width at ${w}`).toBeGreaterThan(10);
      expect(fit.timeRight, `date column is inside its row at ${w}`).toBeLessThanOrEqual(fit.rowRight);
    }
  }
});

// ── System: the AI GPU name and the KPI values at 851 px ──────────────────────────────────────────────────────────────
test('System › AI: the GPU name is readable (vendor words dropped, wraps instead of being cut)', async ({page}) => {
  const board = {...BOARD_AI_ON, computed_at: SHELL_NOW.toISOString(), ai: {...BOARD_AI_ON.ai, runtime: {...(BOARD_AI_ON.ai as {runtime: object}).runtime,
    gpus: [{name: 'NVIDIA GeForce RTX 2060 SUPER Laptop GPU', vram_total: 8 * 1024 ** 3, vram_free: 3.2 * 1024 ** 3, utilization_percent: 41}]}}};
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/ideas/operations/board', r => r.fulfill(json(board)));
  await page.route('**/ai/model', r => r.fulfill(json({state: 'loaded', models: [{name: 'qwen2.5:7b-instruct'}]})));
  for (const w of [1366, 851]) {
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/system?tab=ai');
    const card = page.locator('[data-card="model"]');
    await expect(card).toBeVisible({timeout: 40_000});
    expect(await card.locator('[data-glance]').count(), `GPU rows at ${w}`).toBeGreaterThan(0);   // T-2532: glance rows
    // T-2581: one check per glance row (a locator matching several rows cannot be evaluated as one element)
    const cut: string[] = [];
    for (const row of await card.locator('[data-glance]').all()) cut.push(...await cutTexts(row));
    expect(cut, `GPU rows at ${w}`).toEqual([]);
  }
});

async function openSystem(page: Page, w: number) {
  await page.setViewportSize({width: w, height: 768});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/ideas/operations/board', r => r.fulfill(json({...BOARD_AI_ON, computed_at: SHELL_NOW.toISOString()})));
  await page.goto('/system?view=services');   // T-2445: the six service KPIs are System › Services
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

test('System KPIs at 851 px: every shown value is whole (the change words give way, never the figure)', async ({page}) => {
  await openSystem(page, 851);
  const values = page.locator('.ui-kpi:not([data-kpi-hidden]) .ui-kpi-value');
  await expect(values.first()).toBeVisible();
  const cut = await values.evaluateAll(els => els.filter(e => {
    const v = e.getBoundingClientRect(), card = e.closest('.ui-kpi')!.getBoundingClientRect();
    return e.scrollWidth > e.clientWidth + 1 || v.right > card.right + 1 || v.width < 8;
  }).map(e => e.textContent));
  expect(cut, 'no KPI value is cut').toEqual([]);
});
