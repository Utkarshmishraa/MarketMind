import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';

// Owner review, Saturday 17 Oct 2026 (market closed), Settings and Trades. Every backend body is a SIMULATED fixture
// (the catch-all below refuses anything unmocked) and the clock is fixed to that Saturday, 11:12 IST. The session
// schedule and the NSE holiday calendar are the real config files the server reads. On the old pages every test fails:
//   Settings: "Last new entry · INDEX.close · policy", "Plan exit (time stop) · INDEX.close", "15:15 (0 min before the
//             15:15 cash close)", the glossary "Release window: 15:45-20:00 IST ... 08:30-15:45 freeze" and visible
//             ticket ids ("(T-882)", "T-187", "(T-400 section 10)", "D-006", registry labels "removed (T-882)").
//   Trades:   "STALE · fills synced 11:08:00 (4 min)" on a Saturday; the Journal view's "Reconcile the day · UNAVAILABLE:
//             no reconcile endpoint exists yet (backend ticket T-391.BE2)" plus a paragraph.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const NOW = new Date('2026-10-17T11:12:00+05:30');   // Saturday: no NSE session
const at = (hms: string) => new Date(`2026-10-17T${hms}+05:30`).toISOString();
const ID = /\b(?:T|R|D|Q|S|L|B)-\d{3}/;

// GET /api/orchestrator/settings-overview as the server answers on that Saturday (settings_overview.resolve_anchors:
// anchors resolved for the next session, Monday 19 Oct, CAS era)
const RESOLVED = (fields: Record<string, {anchor: string, time: string}>) => ({session_date: '2026-10-19', session_is_today: false, era: 'NSE-CAS-2026-08', fields});
const GATE = {
  mode: 'enforce', min_override_chars: 10, market_open_ist: 'CM_CAS.open', equity_entry_cutoff_minutes_before_close: 0,
  checks: {OPTION: ['fo_ban', 'market_session', 'expiry', 'last_entry_time'], EQUITY: ['market_session', 'last_entry_time', 'risk_reward']},
  non_overridable_checks: ['fo_ban', 'quote_vs_levels', 'expiry', 'market_session'], non_blocking_checks: ['historical_expectancy', 'risk_reward'],
  ban_exempt_underlyings: ['NIFTY', 'BANKNIFTY'],
};
const row = (id: string, value: unknown, enforcement: string, extra: Record<string, unknown> = {}) => ({
  id, value, display: typeof value === 'object' ? JSON.stringify(value) : String(value), enforcement, group: id.split('.')[0],
  label: id, meaning: 'fixture', where: `fixture : ${id}`, ...extra});
const SETTINGS = [
  row('limits.last_entry_time', 'INDEX.close', 'ENFORCED', {label: 'Last entry time', resolved: RESOLVED({'': {anchor: 'INDEX.close', time: '15:15'}})}),
  row('alerts.early_exit.time_stop', {enabled: true, last_exit_ist: 'INDEX.close', minutes_before: 20}, 'ADVISORY',
    {resolved: RESOLVED({last_exit_ist: {anchor: 'INDEX.close', time: '15:15'}})}),
  row('rules.risk_gate_details', GATE, 'ENFORCED'), row('rules.risk_gate_mode', 'enforce', 'ENFORCED'),
  row('rules.backtest_gate_mode', 'shadow', 'ADVISORY'),
  row('ops.freeze_start', 'CM_CAS.open-60m', 'ENFORCED', {group: 'ops'}), row('ops.freeze_end', 'FO.close+5m', 'ENFORCED', {group: 'ops'}),
  // registry text that cites tickets (as the real registry does): shown in plain words, ids only in the tooltip
  row('limits.max_entries_per_day', null, 'NOT_ENFORCED', {label: 'Personal entry-count limit: removed (T-882)',
    meaning: 'Removed (T-882): no personal limit on the number of entries exists (D-006).'}),
];
const BUDGET = {capital: {base: 49407.8, opening_balance: 49407.8, collateral: 0, collateral_relation: 'UNVERIFIED', live_cash: 54773.05, live_cash_as_of: at('11:10:00'), as_of: at('09:02:00')},
  equity: 49407.8, equity_as_of: at('09:02:00'), live_cash: 54773.05, unavailable: {}};

const OPEN = {
  id: 'T1', status: 'OPEN', tradingsymbol: 'NIFTY26O2025200CE', display_name: 'NIFTY 20th w OCT 25200 CE (fixture)', underlying: 'NIFTY', option_type: 'CE',
  kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lots: 1, lot_size: 65, max_quantity: 65, avg_price: 118.2,
  ltp: 131.6, pnl: 871, unrealised: 871, gross_since_entry: 871, gross_since_entry_basis: 'Kite mark × quantity', realised: 0, pnl_pct: 11.34,
  opened_at: new Date('2026-10-16T11:05:00+05:30').toISOString(), price_source: 'KITE_LTP', price_at: at('11:08:00'),
  levels: {status: 'AVAILABLE', stop: 104, targets: [140, 150], method: 'atr', config_version: 'levels-v3'},
  risk_now: {stop: 104, stop_source: 'MIA_RULE', risk_at_stop: 1653.89, exit_charges: 30.1, exit_slippage: 6.76, entry_charges: 20.5, r_multiple_now: 0.94},
  events: [{type: 'POSITION_OPENED', at: new Date('2026-10-16T11:05:00+05:30').toISOString(), price: 118.2}],
};
const POSITIONS = {
  as_of: at('11:08:00'), items: [OPEN],
  day: {realised: 0, closed_gross: 0, costs: 0, unrealised: 871, open_legs: 1, entries_today: 0},
  // the last successful Kite read was 4 minutes before NOW: older than quote_stale_seconds, but nothing trades today
  sync: {last_ok_sync_at: at('11:08:00'), last_sync_at: at('11:08:00'), last_sync_status: 'OK', market: 'CLOSED'},
};

async function mockBackends(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  const base = new URL(BASE_URL);
  await page.route('**/*', async route => {   // refuse everything not mocked below (registered first, so specific routes win)
    const u = new URL(route.request().url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(u)) return route.fallback();
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/orchestrator/api/orchestrator/settings-overview*', route => route.fulfill(json({generated_at: at('11:12:00'), settings: SETTINGS})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json(BUDGET)));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({enforcement: 'ADVISORY', blocking: false, realised_net: 0, open_risk: 1653.89, used: 1653.89, legs: []})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json(POSITIONS)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [], totals: null})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'MARKET_CLOSED', label: 'market closed (simulated)'}})));
}

async function open(page: Page, path: string) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockBackends(page);
  await page.goto(path);
}

// T-1394 port (spec 6.8): every setting is read and searched on demand in the drawer of System › Health ("Search every
// setting"); the always-open settings section of the old overview (T-1022) was retired with it.
const SETTINGS_BOX = '.ui-drawer[data-open="true"] [data-testid="system-settings"]';
async function openRules(page: Page) {
  await open(page, '/system');
  await page.getByRole('button', {name: 'Search every setting'}).click({timeout: 30_000});
  const settings = page.locator(SETTINGS_BOX);
  await settings.getByRole('searchbox', {name: 'Search settings'}).fill('Last entry time');
  await expect(settings.getByText('Last entry time', {exact: true})).toBeVisible();
}

test('System settings shows the resolved session time, with the schedule anchor in its tooltip', async ({page}) => {
  await openRules(page);
  const last = page.locator(`${SETTINGS_BOX} dl > div`).filter({has: page.getByText('Last entry time', {exact: true})});
  const value = last.locator('dd');
  await expect(value).toHaveText('15:15 next session, Mon, 19 Oct');
  await expect(value).toHaveAttribute('title', /session-schedule anchor INDEX\.close/);
  await expect(value).not.toContainText('INDEX.close');
  await page.locator(`${SETTINGS_BOX} [aria-label="Search settings"]`).fill('time stop');
  const stop = page.locator(`${SETTINGS_BOX} dl > div`).filter({has: page.getByText('alerts early exit time stop', {exact: true})});
  await expect(stop.locator('dd')).toContainText('15:15');
  await expect(stop.locator('dd')).toHaveAttribute('title', /session-schedule anchor INDEX\.close/);
  const main = await page.locator('main').innerText();
  expect(main).not.toMatch(/INDEX\.close|\bpolicy\b|cash close|0 min before/);
});

test('System settings stays searchable with plain labels and no release policy IDs', async ({page}) => {
  await openRules(page);
  await page.locator(`${SETTINGS_BOX} [aria-label="Search settings"]`).fill('Last entry time');
  await expect(page.locator(SETTINGS_BOX)).toContainText('15:15');
  const body = await page.locator('body').innerText();
  expect(body).not.toMatch(ID);
});

test('System settings keeps internal registry identifiers out of visible text', async ({page}) => {
  await openRules(page);
  const visible = await page.locator('body').innerText();
  expect(visible.match(ID), 'no internal id on the owner screen').toBeNull();
});

test('System settings glossary explains the schedule-based freeze in plain words', async ({page}) => {
  await open(page, '/system?view=settings');
  await page.getByText('Glossary for this page', {exact: true}).click();
  const release = page.locator('[data-term="Release window"]');
  await expect(release).toContainText('No changes from 60 min before the cash open to 5 min after the F&O close on trading days');
  await expect(release).not.toContainText(/UNAVAILABLE|08:15|15:45/);
});

test('Trades on a Saturday says market closed, never STALE', async ({page}) => {
  await open(page, '/personal-trades');
  const sync = page.getByTestId('pt-status').getByText(/fills synced/);
  await expect(sync).toHaveText('market closed · fills synced 11:08', {timeout: 30_000});
  await expect(sync).toHaveAttribute('title', /Weekend: no NSE session today; next session Mon, 19 Oct/);
  // T-1394 port: the open P&L tile is the KPI "Open now"; on a closed day its age says when it closed, never STALE
  // (T-1445 wording: "Closed · HH:MM", the stamp of the last fills sync)
  await expect(page.locator('[data-kpi="open"]')).not.toContainText('STALE');
  await expect(page.locator('[data-kpi="open"] .ui-kpi-age')).toHaveText('Closed · 11:08');
  const t = await page.getByTestId('pt-page').innerText();
  expect(t).not.toMatch(/STALE|last 15:30/);
});

test('Trades Journal view: reconcile, a feature that does not exist, is one short line with the detail in its tooltip', async ({page}) => {
  // T-1394 port (spec 6.3): the journal is the "Journal and import" view of Trades › History
  await open(page, '/personal-trades?tab=history');
  await page.getByTestId('history-views').getByRole('button', {name: 'Journal and import'}).click({timeout: 30_000});
  const rec = page.getByTestId('reconcile');
  await expect(rec).toHaveText('Reconcile with the contract note: not available yet', {timeout: 30_000});
  await expect(rec).toHaveAttribute('title', /Console tradebook/);
  const box = await rec.boundingBox();
  expect(box && box.height, 'one line, not a block with a paragraph').toBeLessThanOrEqual(24);
  const t = await page.getByTestId('pt-page').innerText();
  expect(t).not.toMatch(/T-391|backend ticket|no reconcile endpoint|Reconcile the day/);
});
