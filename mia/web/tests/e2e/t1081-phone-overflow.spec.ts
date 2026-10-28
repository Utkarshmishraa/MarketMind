import {test, expect} from './support/test';
import {mockInsightContext} from './support/config-context';
import {BASE_URL} from './support/env';
import {mockDeskList} from './support/chart-fixtures';
import {expectInside, viewport} from './support/layout-relations';
import * as F from '../market-insight-fixtures.js';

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
    if (url.origin === origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1081 fixture: endpoint not mocked'}, 503));
  });

  // Trades: the long order and trade identifiers reproduce the narrow fills-table case.
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({as_of: AT, items: [POSITION], day: {realised: 0, unrealised: 87.5, open_legs: 1}, sync: {last_ok_sync_at: AT, last_sync_status: 'OK', market: 'OPEN'}})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [], totals: null})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'SIMULATED', label: 'simulated fixture'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({enforcement: 'ADVISORY', blocking: false, realised_net: 0, open_risk: 0, used: 0, legs: []})));
  await page.route('**/api/tracker/analytics*', route => route.fulfill(json({period: {}, coverage: {}, overview: {}, equity: [], calendar: [], fixes: [], behaviour: [], limitations: ['Simulated fixture.']})));

  // Insight: use the repository's deterministic mock fixture set; no service or market connection is used.
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));

  // Backtest: only fixture results are rendered, and all run / publish requests remain refused.
  await page.route('**/api/orchestrator/backtest/families*', route => route.fulfill(json(FAMILIES)));
  await page.route('**/api/backtest/runs*', route => route.fulfill(json({runs: []})));

  // Charts: static group labels plus a deliberately long idea label, with empty simulated candles.
  await page.route('**/mia-backend/orchestrator/api/orchestrator/ideas*', route => route.fulfill(json({items: [{idea_id: 'phone-idea',
    status: 'ACTIVE', underlying: 'NIFTY', kind: 'OPTION',
    opened_session: '2026-10-19', entry_at: AT,
    contract: {display_name: 'NIFTY OCT CONTRACT NAME THAT STAYS LONG ON A PHONE WIDTH', tradingsymbol: 'NIFTY26OCT25200CE', exchange: 'NFO'}}]})));
  await page.route('**/api/tracker/personal/positions*', route => route.fulfill(json({items: [POSITION]})));
  // T-1510: the Charts list is the Desk list (the idea is a Decide now card, the leg a My trades row)
  await mockDeskList(page, {positions: [POSITION], ideas: [{idea_id: 'phone-idea', status: 'ACTIVE', underlying: 'NIFTY', symbol: 'NIFTY', kind: 'OPTION', entry_at: AT,
    contract: {display_name: 'NIFTY OCT CONTRACT NAME THAT STAYS LONG ON A PHONE WIDTH', tradingsymbol: 'NIFTY26OCT25200CE', exchange: 'NFO'}}]});
  await page.route('**/broker/kite/trade-journal*', route => route.fulfill(json({status: 'SIMULATED', as_of: AT, items: []})));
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
  // T-1394 port: the fills table is in the "Fills and orders" card's detail; its title opens the drawer, where the table's
  // detail rows still fold under their disclosure. On a phone the grid shows the first cards and a "More (n)" card whose
  // drawer lists the rest (Fills and orders among them), so the table is reached through whichever is on the page.
  await expect(page.locator('[data-card="now"]')).toBeVisible({timeout: 30_000});
  const trade = page.locator('[data-card="trade"]');
  if (await trade.count()) await trade.locator('.ui-card-title').click();
  else await page.locator('[data-card="more"]').click();
  await page.locator('.ui-drawer[data-open="true"] details').filter({has: page.getByTestId('fills-table')}).locator('summary').click();
  await expect(page.getByTestId('fills-table')).toBeVisible();
  await expectInViewport(page, '[data-testid="fills-table"]', 'Trades fills table');
  await expectScrollableBox(page, '[data-testid="fills-table"]', 'Trades fills table');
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
  // T-1394 port: the purpose line is the "How to read this" card, and the results table became one card per family (its
  // long figures wrap inside the card; there is no table scroll box any more): both stay inside the phone width
  const how = page.locator('[data-card="how"]');
  await how.scrollIntoViewIfNeeded();
  await expectInViewport(page, '[data-card="how"]', 'Backtest purpose card');
  const family = page.getByTestId('backtest-family').first();
  await family.scrollIntoViewIfNeeded();
  await expectInViewport(page, '[data-testid="backtest-family"]', 'Backtest family card with long figures');
  expect(await family.evaluate(el => el.scrollWidth <= el.clientWidth + 1), 'family figures fit their card').toBe(true);
  await expectNoDocumentOverflow(page, 'Backtest');

  await page.goto('/chart');
  const decide = page.locator('[data-rail="desk-decide"]');   // T-1510: the Desk list's Ready to take lane
  await expect(decide).toBeVisible();
  await expect(decide.locator(':scope > summary')).toContainText('Ready to take');   // T-1580: the Desk's lane title
  await decide.scrollIntoViewIfNeeded();
  await expectInViewport(page, '[data-rail="desk-decide"] > summary', 'Chart Ready to take lane');
  const rail = await page.locator('[data-side="rail"]').evaluate(el => ({scrollWidth: el.scrollWidth, clientWidth: el.clientWidth}));
  expect(rail.scrollWidth, 'the vertically stacked Chart Desk rail fits without horizontal scrolling').toBeLessThanOrEqual(rail.clientWidth + 1);
  await expect(decide.locator('button').first()).toBeVisible();
  await expectInViewport(page, '[data-rail="desk-decide"] button > small:last-of-type', 'Chart idea row details');
  await expectNoDocumentOverflow(page, 'Charts');
});
