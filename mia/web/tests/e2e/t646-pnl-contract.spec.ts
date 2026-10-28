import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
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
const dayNet = {value: 680, realised: 900, unrealised: 0, charges: 220, legs: 1, open_legs: 0, state: 'LIVE', stale: false, as_of: asOf, label: 'live'};   // T-2113
const positions = {as_of: asOf, items: [leg], day: {trades: 1, closed_net: 680, closed_gross: 900, costs: 220, unrealised: 0, open_legs: 0, day_net: dayNet}, sync: {market: 'OPEN', last_ok_sync_at: asOf}};
const monitor = {as_of: asOf, counts: {queue: 0, active: 0}, queue: {items: []}, alerts: [], active: [],
  closed_today: {day: {trades: 1, closed_net: 680, closed_gross: 900, costs: 220, unrealised: 0, open_legs: 0, day_net: dayNet}, items: [leg]}};

async function mockBackends(page: Page) {
  await page.clock.setFixedTime(new Date(asOf));
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    const base = new URL(page.url() === 'about:blank' ? BASE_URL : page.url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(u)) return route.fallback();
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
  await page.route('**/api/portfolio/insights*', route => route.fulfill(json({holdingDecisions: []})));
}

// T-1394 port (spec 6.3): the closed leg is in Today's "Closed today" section; its P&L contract (since entry and today)
// is in the "How the money is counted" card's drawer (was the "P&L contract bases" fold of the trade file).
test('T-646 Personal trades v2 consumes the same Tracker contract', async ({page}) => {
  await mockBackends(page);
  await page.goto('/personal-trades');
  await page.getByTestId('lane-closed-today').getByTestId('trade-row').filter({hasText: 'NIFTY OCT 25000 CE'}).click({timeout: 30_000});
  await page.locator('[data-card="basis"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  const contract = drawer.getByTestId('pnl-contract');
  await expect(contract).toContainText('₹1,500.00');
  await expect(contract).toContainText('₹220.00');
  await expect(contract).toContainText('₹1,280.00');
  await expect(drawer.getByTestId('pnl-contract-today')).toContainText('₹680.00');
});

// T-1394 port: the Dashboard's "Your day" fold is the drawer of the KPI "My day, net"; Portfolio is Trades › Holdings,
// whose P&L contract block left (inventory PORT-02: one place, the Trades "How the money is counted" card, above).
test('T-646 Dashboard My day uses the same per-leg contract; Holdings does not repeat it', async ({page}) => {
  await mockBackends(page);
  await page.goto('/dashboard');
  await page.locator('[data-kpi="day"]').click({timeout: 30_000});
  const dashboardContract = page.locator('.ui-drawer[data-open="true"]').getByTestId('dashboard-pnl-contract').getByTestId('pnl-contract');
  await expect(dashboardContract).toContainText('₹1,500.00');
  await expect(dashboardContract).toContainText('₹220.00');
  await expect(dashboardContract).toContainText('₹1,280.00');

  await page.goto('/portfolio');
  await expect(page.getByTestId('portfolio-page')).toBeVisible({timeout: 30_000});
  await expect(page.getByTestId('portfolio-pnl-contract')).toHaveCount(0);
});
