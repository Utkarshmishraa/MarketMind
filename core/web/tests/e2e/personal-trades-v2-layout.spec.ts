import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';
import {boxOf, expectInside, expectNoOverlap, expectSameSize, viewport} from './support/layout-relations';
import {LAYOUT} from '../../lib/ui-layout.js';

// T-532 (T-529 audit V1/V2/V3): Personal trades at 1366x768 and 1920x1080 with SIMULATED Tracker payloads only.
// Every backend request is answered here (a catch-all refuses anything unmocked), so no live personal P&L is read or
// captured. Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test personal-trades-v2-layout   (the gate: bash scripts/client-e2e.sh)
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const istDay = (d: Date) => new Date(d.getTime() + 330 * 60_000).toISOString().slice(0, 10);
// T-807: fixture dates and browser Date share one instant, independent of worker start/duration.
const now = new Date('2026-10-15T10:05:00+05:30');
const today = istDay(now);
const at = (hms: string, day = today) => new Date(`${day}T${hms}+05:30`).toISOString();
const daysAgo = (n: number) => istDay(new Date(now.getTime() - n * 86_400_000));

const OPEN_LEVELS = {
  id: 'O1', status: 'OPEN', tradingsymbol: 'NIFTY26O1322550PE', display_name: 'NIFTY 13th w OCT 22550 PE', underlying: 'NIFTY', option_type: 'PE',
  kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lots: 1, lot_size: 65, max_quantity: 65, avg_price: 150.4,
  ltp: 152.6, pnl: 143, unrealised: 143, gross_since_entry: 143, gross_since_entry_basis: 'Kite mark × quantity', gross_since_entry_reason: null,
  realised: 0, pnl_pct: 1.46, opened_at: at('09:51:00'),
  underlying_ltp: 22550.25, underlying_as_of: new Date(now.getTime() - 75_000).toISOString(), underlying_source: 'SIGNAL_ENGINE',
  levels: {status: 'AVAILABLE', stop: 138.2, targets: [162.5, 171.0, 184.25], underlying_invalidation: 22710, method: 'atr', config_version: 'levels-v3'},
  risk_now: {stop: 138.2, stop_source: 'MIA_RULE', risk_at_stop: 845.2, risk_at_stop_r: 0.14, r_multiple_now: 0.18},
  risk_inputs: {status: 'OPEN', entry_charges: 20.5, partial_exit_charges: 0, current_stop: 138.2, stop_source: 'MIA_RULE'},
  sizing: {budget: null, budget_label: null, risk_at_stop: 488, one_lot_risk: 244, lots_that_fit: null, reason: 'no personal 1R (T-882): facts only'},
  events: [{type: 'POSITION_OPENED', at: at('09:51:00'), price: 150.4}],
};
const OPEN_NO_LEVELS = {
  ...OPEN_LEVELS, id: 'O2', tradingsymbol: 'BANKNIFTY26OCT56500CE', display_name: 'BANKNIFTY OCT 56500 CE', underlying: 'BANKNIFTY', option_type: 'CE',
  underlying_ltp: null, underlying_as_of: null, underlying_source: null, underlying_reason: 'Signal Engine quote has not been captured',
  lot_size: 30, quantity: 30, max_quantity: 30, avg_price: 210, ltp: 204.5, pnl: -165, unrealised: -165,
  gross_since_entry: -165, gross_since_entry_basis: 'Kite mark × quantity', gross_since_entry_reason: null, opened_at: at('10:20:00'),
  levels: {status: 'UNAVAILABLE', stop: null, targets: [], reasons: ['Orchestrator levels unreachable (simulated)']},
  risk_now: {stop: 196, stop_source: 'USER', risk_at_stop: 512, risk_at_stop_r: 0.09, r_multiple_now: -0.39},
  user_plan: {stop: 196, initial_stop: 196, initial_set_at: at('10:21:00'), set_at: at('10:21:00'), source: 'USER', moves: []},
  events: [],
};
const closed = (i: number, day: string) => ({
  id: `C${i}`, status: 'CLOSED', tradingsymbol: `FEDERALBNK26OCT${200 + i}CE`, display_name: `FEDERALBNK OCT ${200 + i} CE`, underlying: 'FEDERALBNK', option_type: 'CE', kind: 'OPTION',
  exchange: 'NFO', product: 'MIS', side: 'BUY', entry_at: at('10:02:00', day), exit_at: at('10:40:00', day), entry_price: 4.5 + i / 10, exit_price: 5.1 + i / 10,
  quantity: 5000, lots: 1, lot_size: 5000, gross_pnl: 3000, net_pnl: 2930.5,
  gross_since_entry: 3000, gross_since_entry_basis: 'FIFO fills, before charges', gross_since_entry_reason: null,
  charges_since_entry: 69.5, charges_since_entry_basis: 'costs.yaml', charges_since_entry_reason: null,
  net_since_entry: 2930.5, net_since_entry_basis: 'gross_since_entry − charges_since_entry', net_since_entry_reason: null,
  pnl_today: 3000, pnl_today_basis: 'exit-day FIFO fills', pnl_today_reason: null,
  charges_today: 69.5, charges_today_basis: 'today orders', charges_today_reason: null,
  net_today: 2930.5, net_today_basis: 'pnl_today − charges_today', net_today_reason: null,
  r_gross: 1.2, r_net: 1.17, r_multiple: 1.2,
  costs: {brokerage: 40, stt: 18, exchange: 6, sebi: 0.01, stamp_duty: 0.2, gst: 5.29, total: 69.5, orders: 2},
  stop: 4.0, stop_source: 'MIA_RULE', outcome: 'T1_BEFORE_STOP', events: ['TARGET_1_HIT'], hold_minutes: 38,
  levels_at_entry: {stop: 4.0, targets: [5.1 + i / 10, 5.6 + i / 10], method: 'atr', config_version: 'levels-v3'},
});
const POSITIONS = {
  as_of: now.toISOString(), items: [OPEN_LEVELS, OPEN_NO_LEVELS, closed(0, today)],
  day: {realised: 2930.5, closed_gross: 3000, costs: 69.5, unrealised: -22, open_legs: 2, entries_today: 3},
  sync: {last_ok_sync_at: now.toISOString(), last_sync_status: 'OK', market: 'OPEN'},
};
const DEGRADED_EMPTY_POSITIONS = {
  as_of: now.toISOString(), items: [], day: {open_legs: 0},
  sync: {last_sync_status: 'DEGRADED', last_ok_sync_at: null, last_sync_at: now.toISOString(), market: 'OPEN'},
};
const TRADES = {items: [closed(0, today), ...Array.from({length: 9}, (_, i) => closed(i + 1, daysAgo(i + 1)))], totals: null};

async function mockBackends(page: Page, positions = POSITIONS, trades: typeof TRADES | (() => typeof TRADES) = TRADES,
  prices = {items: [], quote: {state: 'LIVE', label: 'live (simulated)'}}, fixtureNow = now) {
  await page.clock.setFixedTime(fixtureNow);
  const json = (body: unknown) => ({contentType: 'application/json', body: JSON.stringify(body)});
  // refuse everything not mocked below (registered first, so the specific routes win)
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    const base = new URL(page.url() === 'about:blank' ? BASE_URL : page.url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(u)) return route.fallback();
    return route.fulfill({status: 503, ...json({detail: 'e2e fixture: not mocked'})});
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json(positions)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json(typeof trades === 'function' ? trades() : trades)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json(prices)));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({enforcement: 'ADVISORY', blocking: false, one_r: null, daily_budget: null, realised_net: 2930.5, open_risk: 1357.2, used: null, used_pct: null, legs: []})));   // T-882 facts-only shape
}

test('T-532 at 1280: selected trade details and ladder fit side by side', async ({page}) => {
  await page.setViewportSize({width: 1280, height: 720});
  await mockBackends(page);
  await page.goto('/personal-trades');
  const row = page.getByTestId('trade-row').filter({hasText: 'NIFTY 13th w OCT 22550 PE'});
  await expect(row).toBeVisible({timeout: 30_000});
  await row.click();
  const now = page.locator('[data-card="now"]'), targets = page.locator('[data-card="targets"]');
  await expect(now).toBeInViewport({ratio: 1});
  await expect(targets).toBeInViewport({ratio: 1});
  // T-1441: "Targets & stop" is the first card (top of the first column); Now sits beside or below it, never over it
  await expectNoOverlap(now, targets, 'the Now card does not overlap the Targets & stop card');
  await expectInside(targets, viewport(page), 'the ladder remains inside the viewport', 'x');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'there is no horizontal page scroll').toBe(true);
});
