import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const asOf = '2026-10-08T11:20:00+05:30';
const leg = {
  id: 'T646-C1', status: 'CLOSED', tradingsymbol: 'NIFTY26OCT25000CE', display_name: 'NIFTY OCT 25000 CE', underlying: 'NIFTY', option_type: 'CE', kind: 'OPTION',
  exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 65, lots: 1, lot_size: 65,
  entry_at: asOf, exit_at: asOf, entry_price: 100, exit_price: 123.08, gross_pnl: 1500, net_pnl: 1280,
  costs: {total: 161, orders: 2},
  gross_since_entry: 1500, gross_since_entry_basis: 'FIFO fills, before charges', gross_since_entry_reason: null,
  charges_since_entry: 220, charges_since_entry_basis: 'costs.yaml + broker square-off', charges_since_entry_reason: null,
  net_since_entry: 1280, net_since_entry_basis: 'gross_since_entry − charges_since_entry', net_since_entry_reason: null,
  pnl_today: 900, pnl_today_basis: 'exit-day FIFO fills', pnl_today_reason: null,
  charges_today: 220, charges_today_basis: 'today orders + broker square-off', charges_today_reason: null,
  net_today: 680, net_today_basis: 'pnl_today − charges_today', net_today_reason: null,
  r_gross: 1.5, r_net: 1.28, r_multiple: 1.5, costs_reason: null, outcome: 'T1_BEFORE_STOP',
  levels_at_entry: {stop: 90, targets: [120]}, events: [],
};
const positions = {as_of: asOf, items: [leg], day: {trades: 1, closed_net: 680, closed_gross: 900, costs: 220, unrealised: 0, open_legs: 0}, sync: {market: 'OPEN', last_ok_sync_at: asOf}};
const monitor = {as_of: asOf, counts: {queue: 0, active: 0}, queue: {items: []}, alerts: [], active: [],
  closed_today: {day: {trades: 1, closed_net: 680, closed_gross: 900, costs: 220, unrealised: 0, open_legs: 0}, items: [leg]}};

async function mockBackends(page: Page) {
  await page.clock.setFixedTime(new Date(asOf));
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    const base = new URL(page.url() === 'about:blank' ? BASE_URL : page.url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === '/api/shell/context')) return route.continue();
    return route.fulfill(json({detail: 'T-646 fixture: no live API access'}, 503));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json(positions)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [leg], totals: null})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'LIVE'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => route.fulfill(json(monitor)));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({one_r: null, daily_budget: null, realised_net: 680, open_risk: 0, used: 0, used_pct: 0, legs: []})));
  await page.route('**/broker/kite/status*', route => route.fulfill(json({connected: true})));
  await page.route('**/broker/kite/holdings*', route => route.fulfill(json({items: []})));
  await page.route('**/api/data-sources*', route => route.fulfill(json({selection: {market_data: 'KITE'}})));
  await page.route('**/api/portfolio/insights*', route => route.fulfill(json({holdingDecisions: []})));
}

test('T-646 Personal trades v1 consumes the Tracker contract, including square-off charges', async ({page}) => {
  await mockBackends(page);
  await page.goto('/personal-trades?pt=v1');
  await page.getByText('Closed today (1)', {exact: true}).click();
  const table = page.getByRole('table', {name: /Closed personal trades/});
  const row = table.getByRole('row').filter({hasText: 'NIFTY OCT 25000 CE'}).first();
  await expect(row).toBeVisible({timeout: 30_000});
  await expect(row.locator('[data-contract-field="gross_since_entry"]')).toContainText('₹1,500.00');
  await expect(row.locator('[data-contract-field="charges_since_entry"]')).toContainText('₹220.00');
  await expect(row.locator('[data-contract-field="net_since_entry"]')).toContainText('₹1,280.00');
});

test('T-646 Personal trades v2 consumes the same Tracker contract', async ({page}) => {
  await mockBackends(page);
  await page.goto('/personal-trades?pt=v2');
  await page.getByTestId('closed-toggle').click();
  await page.getByTestId('trade-row').filter({hasText: 'NIFTY OCT 25000 CE'}).click();
  await page.getByText('P&L contract bases').click();
  const contract = page.getByTestId('pnl-contract');
  await expect(contract).toContainText('₹1,500.00');
  await expect(contract).toContainText('₹220.00');
  await expect(contract).toContainText('₹1,280.00');
  await expect(page.getByTestId('pnl-contract-today')).toContainText('₹680.00');
});

test('T-646 Dashboard Your day and Portfolio use the same per-leg contract', async ({page}) => {
  await mockBackends(page);
  await page.goto('/dashboard');
  await page.getByTestId('dashboard-pnl-contract').locator('summary').click();
  const dashboardContract = page.getByTestId('dashboard-pnl-contract').getByTestId('pnl-contract');
  await expect(dashboardContract).toContainText('₹1,500.00');
  await expect(dashboardContract).toContainText('₹220.00');
  await expect(dashboardContract).toContainText('₹1,280.00');

  await page.goto('/portfolio');
  const portfolio = page.getByTestId('portfolio-pnl-contract');
  await portfolio.locator('summary').click();
  const portfolioContract = portfolio.getByTestId('pnl-contract');
  await expect(portfolioContract).toContainText('₹1,500.00');
  await expect(portfolioContract).toContainText('₹220.00');
  await expect(portfolioContract).toContainText('₹1,280.00');
  await expect(portfolio.getByTestId('pnl-contract-today')).toContainText('₹680.00');
});
