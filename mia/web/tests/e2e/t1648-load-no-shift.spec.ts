import fs from 'node:fs';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {candles, mockBackends} from './support/chart-fixtures';
import {KITE_HOLDINGS, NOW, mockTrades} from './support/trades-fixtures';

// T-1648 (post-deploy smoke of 387f5b60, 24 Oct 2026, 1366 x 768): pages moved while their first answers landed, far over
// the one layout-shift budget (mia/config/ui/perf-budget.json defaults.cls = 0.001): Holdings 0.347 (every card moved
// when the Kite holdings answered: a card per holding goes first, so the cash, Kite, summary and imported cards all
// changed places), Charts 0.141 (the notes that come with the candles, "Zerodha session expired ... cached candles" and the
// weekend line, appeared under the chart, shrank the drawn chart and moved the readout row; the off indicator panes
// started full height and collapsed on the first paint). The Desk (framed) is tests/e2e/desk-v2-cases.cjs 'T-1648'.
// SIMULATED backends (support/trades-fixtures, support/chart-fixtures), fixed clock; the slow read is HELD by the test
// until the page has drawn its loading state (released by the test, no timer), as it is live. FUNCTIONAL: the data shows
// once it lands. UX: nothing drawn moves from the first paint (layout-shift entries, buffered) to the settled page.
const BUDGET = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../../config/ui/perf-budget.json'), 'utf8')).defaults.cls as number;

async function recordShifts(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as {__t1648: {cls: number; shifts: string[]}};
    w.__t1648 = {cls: 0, shifts: []};
    const name = (n: Node | null) => {
      const el = n && (n.nodeType === 1 ? n as Element : n.parentElement);
      if (!el) return '?';
      const at = el.closest('[data-testid],[data-card]');
      return `${el.tagName.toLowerCase()} in ${at?.getAttribute('data-testid') || at?.getAttribute('data-card') || '?'}`;
    };
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as Array<{hadRecentInput: boolean; value: number; sources: Array<{node: Node | null; previousRect: DOMRectReadOnly; currentRect: DOMRectReadOnly}>}>) {
        if (e.hadRecentInput) continue;
        w.__t1648.cls += e.value;
        w.__t1648.shifts.push(`${e.value.toFixed(4)}: ${e.sources.map(s => `${name(s.node)} y ${Math.round(s.previousRect.y)} -> ${Math.round(s.currentRect.y)}, x ${Math.round(s.previousRect.x)} -> ${Math.round(s.currentRect.x)}`).join('; ')}`);
      }
    }).observe({type: 'layout-shift', buffered: true});
  });
}
async function settledShifts(page: Page) {
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  return page.evaluate(() => (window as unknown as {__t1648: {cls: number; shifts: string[]}}).__t1648);
}
function held() {
  let release!: () => void;
  const gate = new Promise<void>(r => { release = r; });
  return {gate, release};
}

test('T-1648 Holdings 1366x768: the cards are drawn once, at their places, when the Kite holdings answer late (CLS under budget)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await recordShifts(page);
  await mockTrades(page);
  const kite = held();
  await page.route('**/zerodha/holdings?*', async route => { await kite.gate; await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(KITE_HOLDINGS)}); });
  await page.goto('/portfolio');
  // what the trader sees first: the KPI strip and the one loading card (no card drawn at a place it will leave)
  await expect(page.locator('.ui-kpis')).toBeVisible({timeout: 40_000});
  await expect(page.locator('.ui-grid')).toBeVisible();
  const first = await page.locator('.ui-grid > [data-card]').evaluateAll(cs => cs.map(c => c.getAttribute('data-card')));
  const loadingCard = page.locator('.ui-grid > [data-card="loading"]');
  await expect(loadingCard).toHaveAttribute('data-rows', '4');
  await expect(loadingCard.getByTestId('portfolio-card-skeleton')).toHaveCount(6);
  kite.release();
  // FUNCTIONAL: every card with its data, a card per Kite holding first
  await expect(page.locator('[data-card="kite"]').getByTestId('kite-holdings-table')).toBeVisible({timeout: 30_000});
  await expect(page.getByTestId('portfolio-cards-loading')).toHaveCount(0);
  const order = await page.locator('.ui-grid > [data-card]').evaluateAll(cs => cs.map(c => c.getAttribute('data-card')));
  expect(order[0], `card order ${order.join(', ')}`).toMatch(/^h-/);
  for (const id of ['kite', 'cash', 'summary', 'imported', 'insights']) expect(order, `card order ${order.join(', ')}`).toContain(id);
  // UX: nothing drawn moved; before the Kite answer only the loading card held the grid
  const v = await settledShifts(page);
  expect(v.cls, v.shifts.join(' | ')).toBeLessThan(BUDGET);
  expect(first, 'cards drawn before the Kite holdings answered').toEqual(['loading']);
});

// The live smoke's Charts page: no open trade, so NIFTY 50 on one pane; Kite expired (cached candles, a partial answer)
// on a Saturday, so two notes come with the candles.
const SAT = '2026-10-10T06:00:00+05:30';
test('T-1648 Charts 1366x768: the notes that come with the candles never shrink a drawn chart (CLS under budget)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(SAT));
  await recordShifts(page);
  await mockBackends(page);
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({items: []})));
  await page.route('**/api/orchestrator/monitor*', route => (new URL(route.request().url()).searchParams.get('view') === 'desk'
    ? route.fulfill(json({view: 'desk', mode: 'LIVE', as_of: new Date().toISOString(), config: {}, alerts: [], active: [], waiting: [], queue: {items: []}, blocked: [], held: [], hard_to_exit: [], notices: [], watch: []}))
    : route.fallback()));
  const history = held();
  await page.route('**/mia-backend/server/zerodha/candles/history*', async route => {
    await history.gate;
    const symbol = new URL(route.request().url()).searchParams.get('symbol') || 'NIFTY 50';
    await route.fulfill(json({symbol, source: 'fixture', is_index: true, candles: candles(25080, 9), levels: {pdh: 25201, pdl: 25061},
      partial: true, error: 'Zerodha session expired. Reconnect Kite in Settings. Showing cached candles only.'}));
  });
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  // first paint: the loading line over the chart frame
  await expect(page.getByTestId('live-chart-empty')).toContainText('Loading candle history', {timeout: 60_000});
  await expect(page.getByTestId('live-chart-below')).toBeHidden();
  await expect(page.getByTestId('live-chart-note-skeleton').first()).toBeVisible();
  history.release();
  // FUNCTIONAL: the chart is drawn and both notes show under it
  await expect(page.getByTestId('live-chart-empty')).toHaveCount(0, {timeout: 30_000});
  const below = page.getByTestId('live-chart-below');
  await expect(below).toBeVisible();
  await expect(below).toContainText('Zerodha session expired');
  await expect(below).toContainText(/weekend/i);
  await expect(page.getByTestId('live-chart-note-skeleton')).toHaveCount(0);
  await expect(page.getByTestId('paired-chart-single')).toBeVisible();
  // UX: nothing drawn moved
  const v = await settledShifts(page);
  expect(v.cls, v.shifts.join(' | ')).toBeLessThan(BUDGET);
});
