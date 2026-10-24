import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';

// T-885 (T-882 client half; owner 16 Oct 2026: "there should be no such personal rules (this is a market standard
// application)"). Trades, Session and Settings → Rules and limits are opened with the T-882 SERVER shapes (GET
// /risk-budget and /risk-day: one_r / risk_pct / daily budget / capital cap null with the 'removed (T-882)' reason;
// Tracker sizing.budget null) and must show FACTS only: rupee risk at the stops, Kite cash with its read time, the
// capital base from Kite, trade R. No 1R, "R (acct)", daily budget, risk percent, capital cap or trades-per-day text may
// appear (not even as an "UNAVAILABLE: 1R" leftover). On the old client every page fails: Trades printed "Daily budget
// ADVISORY: UNAVAILABLE", Session the "1R" / "Daily budget" / "Capital cap" rows, Settings the "Risk per trade (1R)" panel.
// SIMULATED payloads only (every backend request is answered here or by the safety net); the clock is fixed.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const AT = '2026-10-16T11:41:58+05:30';   // Friday 16 Oct 2026, mid-session
const NOW = new Date(AT);
const at = (hms: string) => new Date(`2026-10-16T${hms}+05:30`).toISOString();
const REMOVED = 'removed (T-882): no personal rule; no SEBI / NSE / broker source sets a risk percent, daily budget or capital cap, so sizing shows facts only';
const CASH_AT = at('11:40:58');   // read one minute before NOW

// GET /api/orchestrator/risk-budget after T-882 (SIMULATED figures)
const RISK_BUDGET = {
  label: 'Facts only', enforced: false, confirmed: false,
  capital: {base: 49407.8, source: 'KITE', as_of: at('09:02:00'), kite_fetched_at: at('09:02:00'), opening_balance: 49407.8, collateral: 0,
    collateral_relation: 'UNVERIFIED', cap_rupees: null, cap_binds: false, live_cash: 54773.05, live_cash_as_of: CASH_AT},
  equity: 49407.8, equity_source: 'KITE', equity_as_of: at('09:02:00'), live_cash: 54773.05,
  risk_pct: null, one_r: null, daily_limit_r: null, daily_budget_rupees: null, daily_budget_pct_of_base: null,
  max_capital_per_trade_pct: null, max_capital_per_trade_rupees: null, recommended: {}, your_setting: {},
  unavailable: {risk_pct: REMOVED, daily_limit_r: REMOVED, max_capital_per_trade_pct: REMOVED, one_r: REMOVED, daily_budget_rupees: REMOVED, max_capital_per_trade_rupees: REMOVED},
  notes: ['Facts only (T-882): no personal risk percent, daily budget or capital cap; nothing is blocked.'],
};
// GET /api/orchestrator/risk-day after T-882: no budget, remaining, used_pct or 1R; realised net, open risk, used computed
const RISK_DAY = {
  enforcement: 'ADVISORY', blocking: false, daily_budget: null, remaining: null, used_pct: null, one_r: null, one_r_available: null,
  realised_net: -120.5, open_risk: 1653.89, used: 1774.39,
  legs: [{name: 'NIFTY 16th w OCT 25200 CE', pnl_at_stop: -1653.89, current_stop: 104, reason: null}],
  unavailable: {daily_budget: REMOVED, one_r: REMOVED},
  account: {live_cash: 54773.05, live_cash_as_of: CASH_AT, opening_balance: 49407.8, unavailable: null},
};
const OPEN = {
  id: 'T1', status: 'OPEN', tradingsymbol: 'NIFTY26O1625200CE', display_name: 'NIFTY 16th w OCT 25200 CE', underlying: 'NIFTY', option_type: 'CE',
  kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lots: 1, lot_size: 65, max_quantity: 65, avg_price: 118.2,
  ltp: 131.6, pnl: 871, unrealised: 871, gross_since_entry: 871, gross_since_entry_basis: 'Kite mark × quantity', realised: 0, pnl_pct: 11.34,
  opened_at: at('11:05:00'), price_source: 'KITE_WS_TICK_LAST', price_state: 'last trade', price_at: at('11:41:50'),
  levels: {status: 'AVAILABLE', stop: 104, targets: [140, 150], method: 'atr', config_version: 'levels-v3'},
  risk_now: {stop: 104, stop_source: 'MIA_RULE', risk_at_stop: 1653.89, risk_at_stop_r: null, exit_charges: 30.1, exit_slippage: 6.76, entry_charges: 20.5, r_multiple_now: 0.94},
  risk_inputs: {status: 'OPEN', entry_charges: 20.5, partial_exit_charges: 0, current_stop: 104, stop_source: 'MIA_RULE'},
  // Tracker sizing after T-882: no personal 1R
  sizing: {budget: null, budget_label: null, risk_at_stop: 923, one_lot_risk: 923, lots_that_fit: null, flag: null, text: null, reason: 'no personal 1R (T-882): facts only'},
  events: [{type: 'POSITION_OPENED', at: at('11:05:00'), price: 118.2}],
};
const POSITIONS = {
  as_of: NOW.toISOString(), items: [OPEN],
  day: {realised: -120.5, closed_gross: 0, costs: 0, unrealised: 871, open_legs: 1, entries_today: 2, entries_limit: null, entries_advisory: null},
  sync: {last_ok_sync_at: at('11:41:55'), last_sync_status: 'OK', market: 'OPEN'}, quote: {stream: {connected: true}},
};

// Text that must never appear on these pages after T-882 / T-885.
const PERSONAL_RULES = /\b1R\b|R \(acct\)|account R|daily budget|risk %|risk percent|risk per trade|capital cap|trades per day|cooldown/i;

async function mockBackends(page: Page) {
  const json = (body: unknown, code = 200) => ({status: code, contentType: 'application/json', body: JSON.stringify(body)});
  const base = new URL(BASE_URL);
  await page.route('**/*', async route => {   // refuse everything not mocked below (registered first, so specific routes win)
    const u = new URL(route.request().url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(u)) return route.fallback();
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json(RISK_BUDGET)));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json(RISK_DAY)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json(POSITIONS)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [], totals: null})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'LIVE', label: 'live (simulated)'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/session/mode*', route => route.fulfill(json({mode: 'LIVE', session: 'ACTIVE', trading_day: true, calendar_verified: true, label: 'LIVE', closes_in_seconds: 13_000})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/settings-overview*', route => route.fulfill(json({settings: [
    {id: 'rules.trading_mode', value: 'SHADOW', display: 'SHADOW', enforcement: 'ENFORCED'}, {id: 'engine.mode', value: 'observe', display: 'observe', enforcement: 'ENFORCED'}]})));
}

async function open(page: Page, path: string) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockBackends(page);
  await page.goto(path);
  await page.addStyleTag({content: 'nextjs-portal { display: none !important; }'});   // dev-only error overlay
}

const visibleText = (page: Page) => page.locator('body').innerText();

// T-1394 port (spec 2 / 6.3): open risk at the stops is in the Market & status panel only (absent from the Trades page);
// the per-trade loss to the stop is the "At the stop" card; Kite cash with its read age is in that card's risk details
// (drawer) and on Trades › Holdings; legs opened today are in the Net today KPI's drawer. Still no 1R / daily budget.
test('T-885 Trades shows facts only: open risk, Kite cash with its age, no 1R or daily budget', async ({page}) => {
  await open(page, '/personal-trades');
  const root = page.getByTestId('pt-page');
  await expect(root).toBeVisible();
  await expect(page.getByTestId('market-panel').getByTestId('market-open-risk')).toContainText('risk ₹1,654 at stops', {timeout: 30_000});
  await expect(page.locator('[data-card="stop"]').getByTestId('risk-sentence')).toContainText('you lose about ₹1,653.89 including charges.');
  expect(await page.evaluate(() => (document.querySelector('[data-ui-page]') as HTMLElement).innerText), 'open risk and Kite cash are not repeated on the page')
    .not.toMatch(/Open risk|Kite cash/);
  await page.locator('[data-kpi="net"]').click();
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('net-today-detail')).toContainText('Trades opened today: 2 (count only, no limit)');
  await page.keyboard.press('Escape');
  expect(await visibleText(page), 'Trades must show no personal-rule text').not.toMatch(PERSONAL_RULES);
  // the trade's risk step (At the stop card's drawer): rupees per lot and Kite cash with its age, no 1R row
  await page.locator('[data-card="stop"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  const details = drawer.locator('details', {hasText: 'Risk per lot'}).first();
  await details.locator('summary').click();
  await expect(details).toContainText('Risk per lot (entry stop, gross)');
  await expect(details).toContainText('₹923.00');
  await expect(details).toContainText('₹54,773.05 · read 1 min ago');
  await expect(page.getByTestId('daily-budget')).toHaveCount(0);
  await page.keyboard.press('Escape');
  const t = await visibleText(page);
  expect(t).toContain('decision support, not advice');
  expect(t, 'Trades must show no personal-rule text').not.toMatch(PERSONAL_RULES);
});

// T-1394 port: /session redirects to /system; the account facts block is on System › Checks (the Session component).
test('T-885 Session shows account facts (Kite base, cash, open risk), no 1R / daily budget / capital cap rows', async ({page}) => {
  await open(page, '/system?view=checks');
  const block = page.locator('[data-block="risk"]').first();
  await expect(block).toBeAttached({timeout: 30_000});
  await expect(block).toContainText('Account facts today');
  await expect(block).toContainText('Capital base (Kite)');
  await expect(block).toContainText('₹49,407.80');
  await expect(block).toContainText('Kite cash now');
  await expect(block).toContainText('₹54,773.05 · read 11:40');
  await expect(block).toContainText('Open risk at the stops');
  await expect(block).toContainText('₹1,653.89');
  const t = await visibleText(page);
  expect(t, 'Session must show no personal-rule text').not.toMatch(PERSONAL_RULES);
});

// T-1394 port (spec 6.8): every setting is read and shown on demand in the drawer of System › Health ("Search every
// setting"); the always-open settings section (T-1022) was retired with the three-column overview.
test('T-885 System settings stay grouped and show only the existing account mode facts', async ({page}) => {
  await open(page, '/system');
  await page.getByRole('button', {name: 'Search every setting'}).click({timeout: 30_000});
  const settings = page.locator('.ui-drawer[data-open="true"]').getByTestId('system-settings');
  await settings.getByRole('searchbox', {name: 'Search settings'}).fill('rules.trading_mode');
  await expect(settings).toContainText('SHADOW');
  await settings.getByRole('searchbox', {name: 'Search settings'}).fill('engine.mode');
  await expect(settings).toContainText('observe');
  await expect(page.getByRole('textbox', {name: /risk/i})).toHaveCount(0);
  const t = await visibleText(page);
  expect(t, 'System settings must show no personal-rule text').not.toMatch(PERSONAL_RULES);
});
