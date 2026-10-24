import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {NOW, mockTrades} from './support/trades-fixtures';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import * as F from '../market-insight-fixtures.js';

// Live findings on production f314c097 (23 Oct 2026), each with its root cause; SIMULATED payloads in the services' own
// shapes, fixed clock. Every test fails on the old page.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

// (3) Trades › History › Performance showed "Net P&L —" (n=99) beside a win rate and an equity curve. Root cause: the
// Tracker (trade_tracker/analytics.py overview) sends net_pnl.value only when EVERY closed trade has its charges; with one
// trade without charges it sends value null, the sum of the others as partial_value, n and n_missing_costs. The page read
// only `value`. Now the partial sum is shown with its coverage in words.
const ANALYTICS = {
  period: {from: '2026-10-01', to: '2026-10-23', key: 'month'},
  coverage: {trades: 100, sessions: 16, pnl_unknown: 1, r_unknown: 0},
  overview: {n_trades: 100, n_priced: 99, n_excluded: 1,
    net_pnl: {value: null, n: 99, n_missing_costs: 1, partial_value: -12345.5},
    gross_pnl: {value: -9800, n: 100, n_unknown: 0},
    win_rate: {value: 0.4545, ci95: [0.36, 0.55], n: 99, flat: 0, headline: true, min_n: 30},
    expectancy: {value: -124.7, n: 99}, charges: {value: 2545.5, n: 99}, max_drawdown: {value: -15000, n: 99}, streaks: {longest_loss: 6, n: 99}},
  equity: [{date: '2026-10-22', equity: -10000, drawdown: -12000}, {date: '2026-10-23', equity: -12345.5, drawdown: -15000}],
  calendar: [{date: '2026-10-22', net_pnl: -10000, n_trades: 50}, {date: '2026-10-23', net_pnl: -2345.5, n_trades: 49}],
};

test('Performance: Net P&L shows the sum of the trades with charges and says how many are without (never a blank dash)', async ({page}) => {
  await mockTrades(page);
  await page.route('**/api/tracker/analytics*', r => r.fulfill(json(ANALYTICS)));
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/personal-trades?tab=history');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.getByTestId('history-views').getByRole('button', {name: 'Performance'}).click();
  const figures = page.getByLabel('Performance figures');
  await expect(figures).toContainText('Win rate');
  const net = figures.locator('[class*="kpi"]').filter({hasText: 'Net P&L'}).first();
  await expect(net).toContainText('₹12,345');
  await expect(net).toContainText('99 of 100 trades with charges');
  await expect(net).toContainText('1 without charges not counted');
});

// (4) News › Knowledge "What it has read" showed 14,343 and 4,521 with no labels. Root cause: AIAD sends
// sourceTypes [{sourceType, count}] (aiad/knowledge/store.py); the card read `type` / `name`. Now each row is named in words.
test('News › Knowledge: every "What it has read" count has a plain label', async ({page}) => {
  const board = {...BOARD_AI_ON, computed_at: SHELL_NOW.toISOString(), ai: {...BOARD_AI_ON.ai, knowledge: {...(BOARD_AI_ON.ai as {knowledge: object}).knowledge,
    source_types: [{sourceType: 'news', count: 14343}, {sourceType: 'orchestrator_evidence', count: 4521}, {sourceType: 'market_event', count: 37}]}}};
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', r => r.fulfill(json(board)));
  await page.goto('/news?tab=knowledge');
  const card = page.locator('[data-card="read"]');
  await expect(card).toContainText('14,343', {timeout: 40_000});
  const rows = await card.locator('[data-row]').evaluateAll(els => els.map(e => [e.querySelector('dt')!.textContent!.trim(), e.querySelector('dd')!.textContent!.trim()]));
  expect(rows).toEqual([['News stories', '14,343'], ['Desk evidence', '4,521'], ['Market events', '37']]);
});

async function mockOptions(page: Page, oi = F.OI) {
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(new URL(r.request().url()).pathname.endsWith('/BANKNIFTY')
    ? {...oi, symbol: 'BANKNIFTY', atm_strike: 54900, spot_price: 54925.7} : oi)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
}

// (5) Options: the "BANKNIFTY today" card drew NIFTY 50 breadth. Root cause: the index feed has ONE breadth, counted over
// the NIFTY 50 constituents (insight_data/chain.py _build_indices); the card showed it for whichever index was selected.
test('Options: "BANKNIFTY today" never shows the NIFTY 50 breadth; NIFTY keeps it', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/market-insight?index=BANKNIFTY');
  await expect(page.getByTestId('market-insight-screen')).toHaveAttribute('data-symbol', 'BANKNIFTY', {timeout: 40_000});
  const move = page.locator('[data-card="move"]');
  await expect(move.locator('.ui-card-title')).toHaveText('BANKNIFTY today');
  await expect(move.locator('[data-viz="breadth"]')).toHaveCount(0);
  await expect(move).not.toContainText(/14 up|NIFTY 50 breadth/);
  await expect(move).toContainText('BANKNIFTY breadth: not in the index feed');
  await page.goto('/market-insight');
  await expect(page.locator('[data-card="move"] .ui-card-title')).toHaveText('NIFTY today', {timeout: 40_000});
  await expect(page.locator('[data-card="move"] [data-viz="breadth"]').first()).toContainText('14 up');
});

// (6) Options OI timeline drew a flat block with a vertical spike. Root cause: the recorder stores the two nearest expiries
// every minute (T-599) and insight_data's timeline read every snapshot of the day, so each minute had two points (front and
// next expiry) and the line jumped between their totals. Now the service serves one expiry and the chart draws the
// payload's expiry only.
test('Options OI timeline: one point per minute of the shown expiry, no jump between two expiries', async ({page}) => {
  const timeline: Record<string, unknown>[] = [];
  for (let m = 0; m < 30; m++) {
    const hh = 9 + Math.floor((16 + m) / 60), mm = (16 + m) % 60;
    const time = `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`;
    const at = `2026-10-07T${time}:00+05:30`;
    timeline.push({time, timestamp: at, expiry: '2026-10-13', spot: 24980 + m, ce_oi: 61_000_000 + m * 20_000, pe_oi: 64_000_000 + m * 30_000, ce_oi_chg: m * 1000, pe_oi_chg: m * 2000, pcr: 1.05});
    timeline.push({time, timestamp: at, expiry: '2026-10-20', spot: 24980 + m, ce_oi: 9_000_000 + m * 5_000, pe_oi: 8_000_000 + m * 4_000, ce_oi_chg: m * 100, pe_oi_chg: m * 200, pcr: 0.9});
  }
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page, {...F.OI, timeline});
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.getByTestId('mi-tools').locator('[data-drawer-launcher="oi"] button').click();
  const chart = page.getByRole('img', {name: 'NIFTY intraday OI timeline'});
  await expect(chart).toBeVisible();
  const line = await chart.locator('path[stroke="var(--sell-text)"]').getAttribute('d');
  const ys = [...(line || '').matchAll(/[ML] [\d.]+ ([\d.]+)/g)].map(x => Number(x[1]));
  expect(ys.length, 'one call-OI point per recorded minute').toBe(30);
  const jumps = ys.slice(1).map((y, i) => Math.abs(y - ys[i]));
  expect(Math.max(...jumps), 'no vertical jump between two expiries').toBeLessThan(20);
});
