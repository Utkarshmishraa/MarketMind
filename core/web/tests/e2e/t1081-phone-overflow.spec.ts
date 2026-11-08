import {test, expect} from './support/test';
import {mockInsightContext} from './support/config-context';
import {BASE_URL} from './support/env';
import {expectInside, viewport} from './support/layout-relations';
import * as F from '../market-insight-fixtures.js';
import {routeBacktestView} from './support/backtest-view-fixture';

const NOW = new Date('2026-10-19T07:30:00+05:30');
const AT = NOW.toISOString();
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

const POSITION = {
  id: 'phone-fill-overflow', status: 'OPEN', tradingsymbol: 'NIFTY26OCT25200CE',
  display_name: 'NIFTY 27th October 25200 CE (simulated phone fixture)', underlying: 'NIFTY', kind: 'OPTION', option_type: 'CE',
  exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 50, lot_size: 25, avg_price: 120.5, ltp: 122.25,
  pnl: 87.5, unrealised: 87.5, opened_at: '2026-10-19T09:20:00+05:30',
  levels: {status: 'AVAILABLE', stop: 110, targets: [130, 140], underlying_invalidation: 25100},
  fills: [{time: AT, side: 'BUY', qty: 50, price: 120.5, effect: 'OPEN',
    trade_id: 'TRADE-IDENTIFIER-EXTENDED-TO-EXERCISE-PHONE-WIDTH-OVERFLOW-1234567890',
    order_id: 'ORDER-IDENTIFIER-EXTENDED-TO-EXERCISE-PHONE-WIDTH-OVERFLOW-0987654321'}],
  fill_count: 1,
};
// Owner 8 Nov 2026 (Trades rebuild): the same leg as a closed trade of the page's one view, and its file with the long ids
const CLOSED_ROW = {id: 'phone-fill-overflow', rev: 'r1', name: POSITION.display_name, symbol: POSITION.tradingsymbol, side: 'BUY',
  underlying: 'NIFTY', qty: 50, entry: 120.5, exit: 122.25, net: 67.5, pct: 1.5, r: 0.2, entry_at: AT, exit_at: AT, day: '2026-10-19',
  word: 'won', help: null};
const VIEW = {rev: 'phone-1', built_at: AT, full: true, parts: {open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: [CLOSED_ROW]},
  totals: {state: 'ok', today: {label: 'Mon 19 Oct', is_today: true, net: 67.5, trades: 1, won: 1, lost: 0, open: 0, word: 'live'},
    week: {label: 'Week from Mon 19 Oct', net: 67.5, trades: 1, won: 1, lost: 0, unknown: 0, word: 'up', help: 'simulated'}},
  kite: {state: 'not_compared', word: 'not compared', reason: 'simulated phone fixture', kite_total: null, mm_total: null, difference: null, rows: []},
  sync: {at: AT, word: 'ok', market: 'OPEN', help: 'simulated'}}};
const FILE = {item: {...POSITION, status: 'CLOSED', entry_price: 120.5, exit_price: 122.25, entry_at: AT, exit_at: AT, net_since_entry: 67.5,
  gross_since_entry: 87.5, charges_since_entry: 20, review: {checks: []}, events: []}};

const FAMILIES = {
  state: 'OK', config_version: 'phone-fixture',
  run: {run_id: 'phone-run', finished_at: AT, status: 'COMPLETE'},
  freshness: {state: 'CURRENT', stale: false},
  basis: 'Simulated test fixture. The table deliberately uses long, unbroken values to exercise its own horizontal scroll box.',
  families: [{family: 'STAGED_BREAKOUT', side: 'CE', trades: 123456789, expectancy_rs: -123456.78,
    t1_rate: 0.5622, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED'}],
};

async function mockBackends(page: import('@playwright/test').Page) {
  const origin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === origin && !url.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1081 fixture: endpoint not mocked'}, 503));
  });

  // Trades: the long order and trade identifiers reproduce the narrow fills-table case.
  await page.route('**/api/trades/personal/view*', route => route.fulfill(json(VIEW)));
  await page.route('**/api/trades/personal/closed/*', route => route.fulfill(json(FILE)));
  await page.route('**/api/ideas/risk-day*', route => route.fulfill(json({enforcement: 'ADVISORY', blocking: false, realised_net: 0, open_risk: 0, used: 0, legs: []})));

  // Insight: use the repository's deterministic mock fixture set; no service or market connection is used.
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-data/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-data/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-data/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-data/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-data/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-data/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-data/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-data/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-data/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));

  // Backtest: only fixture results are rendered, and all run / publish requests remain refused.
  await routeBacktestView(page, FAMILIES);

  // Charts: static group labels plus a deliberately long idea label, with empty simulated candles.
  await page.route('**/api/ideas/list*', route => route.fulfill(json({items: [{idea_id: 'phone-idea',
    status: 'ACTIVE', underlying: 'NIFTY', kind: 'OPTION',
    opened_session: '2026-10-19', entry_at: AT,
    contract: {display_name: 'NIFTY OCT CONTRACT NAME THAT STAYS LONG ON A PHONE WIDTH', tradingsymbol: 'NIFTY26OCT25200CE', exchange: 'NFO'}}]})));
  await page.route('**/api/trades/personal/positions*', route => route.fulfill(json({items: [POSITION]})));
  // T-3272: the Charts page's one chart view read (no candles: the empty chart state)
  await page.route(url => /\/zerodha\/chart\/view(\/mine)?$/.test(url.pathname), route => route.fulfill(json({chart: {source: 'SIMULATED', candles: []},
    underlying: null, alerts: {status: 'AVAILABLE', reason: '', items: []}, journal: {status: 'AVAILABLE', reason: '', items: []}, oi: null})));
  await page.route('**/zerodha/candles/history*', route => route.fulfill(json({source: 'SIMULATED', candles: []})));
}

async function expectNoDocumentOverflow(page: import('@playwright/test').Page, pageName: string) {
  const width = await page.evaluate(() => ({document: document.documentElement.scrollWidth, viewport: innerWidth}));
  expect(width.document, `${pageName} has no page-level horizontal scroll`).toBeLessThanOrEqual(width.viewport + 1);
}

async function expectInViewport(page: import('@playwright/test').Page, selector: string, label: string) {
  await expectInside(page.locator(selector), viewport(page), `${label} starts and ends inside the viewport`, 'x');
}

async function expectScrollableBox(page: import('@playwright/test').Page, selector: string, label: string) {
  const scroll = await page.locator(selector).evaluate(el => ({
    overflowX: getComputedStyle(el).overflowX,
    clientWidth: el.clientWidth,
    scrollWidth: el.scrollWidth,
  }));
  expect(['auto', 'scroll'], `${label} owns horizontal overflow`).toContain(scroll.overflowX);
  expect(scroll.scrollWidth, `${label} contains scrollable content`).toBeGreaterThan(scroll.clientWidth + 1);
}

test('T-1081 phone width: table boxes, Insight popups, Backtest purpose and Chart idea groups stay within 390px', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.clock.setFixedTime(NOW);
  await mockBackends(page);

  await page.goto('/personal-trades?trade=phone-fill-overflow');
  // owner 8 Nov 2026: ?trade= opens that closed trade's file; its fills table (time, side, qty, price) fits the phone
  await expect(page.locator('[data-card="trade"]').getByTestId('closed-file')).toBeVisible({timeout: 30_000});
  await expect(page.getByTestId('trade-fills')).toBeVisible();
  await expectInViewport(page, '[data-testid="trade-fills"]', 'Trades fills table');
  await expectNoDocumentOverflow(page, 'Trades');

  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible();
  const info = page.locator('[data-info] > button:visible').last();
  await expect(info).toBeVisible();
  await info.click();
  const infoPopup = page.locator('[data-info] [role="note"]:not([hidden])');
  await expect(infoPopup).toBeVisible();
  await expectInViewport(page, '[data-info] [role="note"]:not([hidden])', 'Insight info popup');
  // T-1394 port: the context band and its "Why:" popups were retired (T-1402); its facts are the Options KPIs, whose
  // explanation opens in the drawer: that drawer must stay inside the phone width instead
  await page.keyboard.press('Escape');
  await page.locator('.ui-kpis [data-kpi]').first().click();
  await expectInViewport(page, '.ui-drawer[data-open="true"]', 'Options KPI explanation drawer');
  await page.keyboard.press('Escape');
  await expectNoDocumentOverflow(page, 'Insight');

  await page.goto('/backtesting');
  await expect(page.getByTestId('backtest-families')).toBeVisible();
  // T-3273: one table row per idea type (it scrolls inside its own box on a phone); a row opens its detail in the drawer,
  // and Details is a drawer from the run line: all stay inside the phone width
  const family = page.getByTestId('backtest-family-row').first();
  await family.scrollIntoViewIfNeeded();
  await expectInViewport(page, '[data-testid="backtest-family-row"]', 'Backtest family row with long figures');
  expect(await family.evaluate(el => el.scrollWidth <= el.clientWidth + 1), 'family figures fit their row').toBe(true);
  await family.click();
  await expectInViewport(page, '.ui-drawer[data-open="true"]', 'Backtest family drawer');
  await page.keyboard.press('Escape');
  await page.getByTestId('backtest-details').click();   // T-3273: the one Details drawer
  await expectInViewport(page, '.ui-drawer[data-open="true"]', 'Backtest details drawer');
  await page.keyboard.press('Escape');
  await expectNoDocumentOverflow(page, 'Backtest');

  await page.goto('/chart');
  const mine = page.locator('[data-rail="my-trades"]');   // T-3272: My trades leads the Charts menu
  await expect(mine).toBeVisible();
  await expect(mine.locator(':scope > [data-testid="rail-head"]')).toBeVisible();
  await mine.scrollIntoViewIfNeeded();
  await expectInViewport(page, '[data-rail="my-trades"] > [data-testid="rail-head"]', 'Chart My trades list');
  const rail = await page.locator('[data-side="rail"]').evaluate(el => ({scrollWidth: el.scrollWidth, clientWidth: el.clientWidth}));
  expect(rail.scrollWidth, 'the vertically stacked Charts menu fits without horizontal scrolling').toBeLessThanOrEqual(rail.clientWidth + 1);
  await expect(mine.locator('button').first()).toBeVisible();
  await expectInViewport(page, '[data-rail="my-trades"] button > small:last-of-type', 'Chart trade row details');
  await expectNoDocumentOverflow(page, 'Charts');
});
