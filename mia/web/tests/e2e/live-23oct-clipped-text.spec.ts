import {test, expect, type Locator, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext, mockInsightContext} from './support/config-context';
import {BASE_URL} from './support/env';
import {NOW, POSITIONS, mockTrades} from './support/trades-fixtures';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import * as F from '../market-insight-fixtures.js';

// Live finding on production f314c097 (23 Oct 2026): text cut off on six pages: the Trades orders-at-placement table and
// the "Reconcile: Kite ₹3,990 · N…" pill, the Options Near-the-money drawer line, the Backtest example-trades table, the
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

// ── Trades: the orders-at-placement table (in the result card's drawer) and the reconcile pill ─────────────────────────
const at = (hms: string) => `2026-10-16T${hms}+05:30`;
const liquidity = {day_lots: 13, final: true, band: 'THIN', thin_below_lots: 100, as_of: at('15:29:50'), band_basis: 'fixture'};
const order = (side: string, placed: string, filled: string, wait: number, limit: number, bid: number, ask: number, words: string, cancelled: unknown[] = []) => ({
  side, order_type: 'LIMIT', product: 'NRML', placed_at: at(placed), filled_at: at(filled), wait_s: wait, limit_price: limit, final_price: limit, modifications: 0,
  book_at_placement: {bid, ask, recorded_at: at(placed)}, book_status: 'OK', vs_touch: {against: side === 'BUY' ? 'best ask' : 'best bid', best: side === 'BUY' ? ask : bid,
    gap: Math.abs(limit - (side === 'BUY' ? ask : bid)), resting: true, words}, cancelled_attempts: cancelled, liquidity, lesson: 'fixture lesson'});
const LEG = {
  id: 'CLIP-IEX', status: 'CLOSED', tradingsymbol: 'IEX26OCT107PE', name: 'IEX OCT 107 PE (fixture)', display_name: 'IEX OCT 107 PE (fixture)',
  underlying: 'IEX', option_type: 'PE', kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 4350, lots: 1, lot_size: 4350,
  entry_at: at('11:22:34'), exit_at: at('12:07:56'), entry_price: 2.31, exit_price: 2.05, gross_pnl: -1131, net_pnl: -1180,
  gross_since_entry: -1131, net_since_entry: -1180, charges_since_entry: 49, outcome: 'NO_STOP_RECORDED', events: [], hold_minutes: 45.4,
  fills: [{time: at('11:22:34'), side: 'BUY', qty: 4350, price: 2.31, trade_id: 'f1', order_id: '1001', effect: 'OPEN'},
          {time: at('12:07:56'), side: 'SELL', qty: 4350, price: 2.05, trade_id: 'f2', order_id: '1003', effect: 'CLOSE'}],
  fill_count: 2,
  execution: {status: 'AVAILABLE', reason: null, lesson: 'fixture exit lesson', entry_lesson: 'fixture entry lesson',
    basis: 'Kite order history (read-only) + the recorded quote tape at placement; no depth is recorded.',
    entries: [order('BUY', '11:18:57', '11:22:34', 217, 2.31, 2.39, 2.45, 'below the best seller')],
    exits: [order('SELL', '12:06:58', '12:07:56', 58, 2.05, 1.99, 2.05, 'above the best buyer', [{status: 'CANCELLED', placed_at: at('12:04:10'), ended_at: at('12:06:50'), price: 2.08, quantity: 4350}])]},
};

test('Trades: the orders-at-placement table shows every column in the drawer, nothing cut', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-16T16:10:00+05:30'));
  const base = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(u)) return route.fallback();
    return route.fulfill(json({detail: 'fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({as_of: at('16:05:00'), items: [],
    day: {realised: -1131, closed_gross: -1131, costs: 49, unrealised: 0, open_legs: 0, entries_today: 1},
    sync: {last_ok_sync_at: at('16:05:00'), last_sync_at: at('16:05:00'), last_sync_status: 'OK', market: 'OUTSIDE_SESSION_HOURS'}})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [LEG], totals: null})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'MARKET_CLOSED', label: 'market closed (simulated)'}})));
  await page.goto('/personal-trades');
  await page.getByTestId('trade-row').filter({hasText: 'IEX OCT 107 PE'}).click({timeout: 30_000});
  await page.locator('[data-card="now"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await drawer.getByText('Details: orders and the book at placement').click();
  const table = drawer.getByTestId('execution-table');
  await expect(table.locator('tbody tr')).toHaveCount(2);
  await expect(table.locator('tbody tr').nth(1)).toContainText('bid ₹1.99 / ask ₹2.05');
  const fit = await table.evaluate(t => {
    const body = t.closest('.ui-drawer-body')!.getBoundingClientRect(), r = t.getBoundingClientRect();
    return {tableRight: Math.round(r.right), bodyRight: Math.round(body.right), scroll: (t.closest('.ui-drawer-body') as HTMLElement).scrollWidth - (t.closest('.ui-drawer-body') as HTMLElement).clientWidth};
  });
  expect(fit.tableRight, 'the last column is inside the drawer').toBeLessThanOrEqual(fit.bodyRight);
  expect(fit.scroll, 'no column hidden behind a sideways scroll').toBeLessThanOrEqual(1);
  expect(await cutTexts(table)).toEqual([]);
});

test('Trades: the reconcile pill never cuts its figure; both totals are in its tooltip', async ({page}) => {
  const items = POSITIONS.items as Array<Record<string, unknown>>;
  await mockTrades(page);
  await page.route('**/broker/kite/positions', r => r.fulfill(json({net: items.filter(p => p.status !== 'CLOSED').map(p => ({tradingsymbol: p.tradingsymbol, quantity: 0, pnl: 3990,
    last_price: p.ltp, average_price: p.avg_price, buy_quantity: p.quantity, sell_quantity: p.quantity})), day: []})));
  for (const w of [1366, 851]) {
    await page.clock.setFixedTime(NOW);
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/personal-trades');
    const pill = page.getByTestId('reconcile-state');
    await expect(pill).toHaveAttribute('data-state', 'mismatch', {timeout: 40_000});
    await expect(pill).toHaveText(/^Reconcile: Δ ₹[\d,]+$/);
    await expect(pill).toHaveAttribute('title', /^Reconcile: Kite ₹7,980 · MIA ₹/);
    expect(await cutTexts(pill), `pill at ${w}`).toEqual([]);
  }
});

// ── Options: the Near-the-money drawer line ────────────────────────────────────────────────────────────────────────────
test('Options: the Near-the-money drawer explanation wraps instead of being cut', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.locator('[data-card="atm"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await expect(drawer).toContainText('long build-up');
  expect(await cutTexts(drawer.locator('.ui-drawer-body'))).toEqual([]);
});

// ── Backtest: the example trades of a family (its drawer) ─────────────────────────────────────────────────────────────
test('Backtest: the example-trades table shows Net and Chart inside the drawer at 1366 and 851 px', async ({page}) => {
  const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
  const ex = {wins: [{rank: 0, symbol: 'NIFTY', contract: 'NIFTY26OCT25200CE', entry_at: '2026-10-01T10:15:00+05:30', entry: 120, stop: 108, t1: 140, outcome: 'T1_BEFORE_STOP', net_rupees: 1210}],
    losses: [{rank: 0, symbol: 'BAJAJ-AUTO', contract: 'BAJAJ-AUTO26OCT9000PE', entry_at: '2026-09-30T11:00:00+05:30', entry: 1400.55, stop: 1388.25, t1: 1424.8, outcome: 'STOP_FIRST', exit_reason: 'STOP', net_rupees: -12840}]};
  const fam = {family: 'INTRADAY_BREAKDOWN', side: 'PE', trades: 46635, expectancy_rs: -390, t1_rate: 0.45, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED', examples: ex};
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/orchestrator/backtest/families*', route => route.fulfill(json({state: 'OK', config_version: 'e19781d65813',
    run: {run_id: 'r1', started_at: iso(16 * 3600_000), finished_at: iso(15 * 3600_000), status: 'COMPLETE'},
    freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21', message: 'current'}, basis: 'Replay data, not live results.', families: [fam]})));
  for (const w of [1366, 851]) {
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/backtesting');
    await page.locator('[data-card] .ui-card-title').filter({hasText: /breakdown/i}).first().click({timeout: 40_000});
    const table = page.locator('.ui-drawer[data-open="true"]').getByTestId('backtest-examples');
    await expect(table).toContainText('BAJAJ-AUTO');
    const fit = await table.evaluate(t => {
      const wrap = t.parentElement!;
      return {hidden: wrap.scrollWidth - wrap.clientWidth, last: Math.round(t.querySelector('thead th:last-child')!.getBoundingClientRect().right), right: Math.round(wrap.getBoundingClientRect().right)};
    });
    expect(fit.hidden, `no column behind a sideways scroll at ${w}`).toBeLessThanOrEqual(1);
    expect(fit.last, `the Chart column is in view at ${w}`).toBeLessThanOrEqual(fit.right);
    await expect(table.locator('tbody tr').last()).toContainText('−₹12,840');
    await page.keyboard.press('Escape');
  }
});

// ── News: the dates of the pinned stories ─────────────────────────────────────────────────────────────────────────────
test('News: every pinned story shows its whole date, even with several stock chips', async ({page}) => {
  const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
  const story = (id: string, msAgo: number, tickers: string[]) => ({id, title: `India story ${id} with a fairly long headline (fixture)`, url: `https://publisher.test/${id}`,
    source: 'Google News RSS | The Economic Times', publishedAt: iso(msAgo), region: 'IN', tickers, verification: {sourceCount: 2},
    indiaImpact: [{channel: 'Rates / currency / capital flows', interpretation: 'fixture'}]});
  const feed = {items: [story('a', 20 * 60_000, ['RELIANCE', 'HDFCBANK', 'ICICIBANK', 'BAJAJ-AUTO']), story('b', 26 * 3600_000, ['TATAMOTORS', 'ADANIPORTS', 'SBIN']),
    story('c', 40 * 60_000, ['INFY'])], total: 3, page: {hasMore: false, nextOffset: null},
    ingestion: {sourceCount: 4, activeSources: 7, sourcesCompleted: 7, refreshing: false}, fetchedAt: iso(60_000)};
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', route => route.fulfill(json(BOARD_AI_ON)));
  await page.route(u => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), route => route.fulfill(json(feed)));
  for (const w of [1366, 851]) {
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/news');
    const pinned = page.locator('[data-card="stories-pinned"] [data-testid="news-story"]');
    await expect(pinned.first()).toBeVisible({timeout: 40_000});
    for (const row of await pinned.all()) {
      const fit = await row.evaluate(r => {
        const t = r.querySelector('time')!.getBoundingClientRect(), box = r.getBoundingClientRect();
        return {timeRight: Math.round(t.right), rowRight: Math.round(box.right), width: Math.round(t.width), text: r.querySelector('time')!.textContent};
      });
      expect(fit.width, `date "${fit.text}" has its width at ${w}`).toBeGreaterThan(10);
      expect(fit.timeRight, `date "${fit.text}" is inside its row at ${w}`).toBeLessThanOrEqual(fit.rowRight);
    }
  }
});

// ── System: the AI GPU name and the KPI values at 851 px ──────────────────────────────────────────────────────────────
test('System › AI: the GPU name is readable (vendor words dropped, wraps instead of being cut)', async ({page}) => {
  const board = {...BOARD_AI_ON, computed_at: SHELL_NOW.toISOString(), ai: {...BOARD_AI_ON.ai, runtime: {...(BOARD_AI_ON.ai as {runtime: object}).runtime,
    gpus: [{name: 'NVIDIA GeForce RTX 2060 SUPER Laptop GPU', vram_total: 8 * 1024 ** 3, vram_free: 3.2 * 1024 ** 3, utilization_percent: 41}]}}};
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', r => r.fulfill(json(board)));
  await page.route('**/ai/model', r => r.fulfill(json({state: 'loaded', models: [{name: 'qwen2.5:7b-instruct'}]})));
  for (const w of [1366, 851]) {
    await page.setViewportSize({width: w, height: 768});
    await page.goto('/system?tab=ai');
    const card = page.locator('[data-card="model"]');
    await expect(card).toContainText('RTX 2060 SUPER Laptop GPU free', {timeout: 40_000});
    await expect(card).not.toContainText('NVIDIA GeForce');
    expect(await cutTexts(card.locator('dl')), `GPU rows at ${w}`).toEqual([]);
  }
});

async function openSystem(page: Page, w: number) {
  await page.setViewportSize({width: w, height: 768});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', r => r.fulfill(json({...BOARD_AI_ON, computed_at: SHELL_NOW.toISOString()})));
  await page.goto('/system?view=services');   // T-2445: the six service KPIs are System › Services
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

test('System KPIs at 851 px: every shown value is whole (the change words give way, never the figure)', async ({page}) => {
  await openSystem(page, 851);
  const values = page.locator('.ui-kpi:not([data-kpi-hidden]) .ui-kpi-value');
  expect(await values.count()).toBeGreaterThan(0);
  const cut = await values.evaluateAll(els => els.filter(e => {
    const v = e.getBoundingClientRect(), card = e.closest('.ui-kpi')!.getBoundingClientRect();
    return e.scrollWidth > e.clientWidth + 1 || v.right > card.right + 1 || v.width < 8;
  }).map(e => e.textContent));
  expect(cut, 'no KPI value is cut').toEqual([]);
});
