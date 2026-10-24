import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';

// T-1013: live positions are ordered newest first; closed and expired rows live only in History.
// Every backend request is mocked and all other backend reads fail closed.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const now = new Date('2026-10-19T10:05:00+05:30');
const at = (time: string) => new Date(`2026-10-19T${time}+05:30`).toISOString();
const open = (id: string, name: string, time: string) => ({
  id, status: 'OPEN', tradingsymbol: name, display_name: name, underlying: name, option_type: 'CE', kind: 'OPTION',
  exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 30, lots: 1, lot_size: 30, avg_price: 100,
  ltp: 101, pnl: 30, unrealised: 30, realised: 0, opened_at: at(time), levels: {status: 'UNAVAILABLE', targets: []},
  risk_now: {stop: null}, events: [],
});
const closed = {
  id: 'CLOSED', status: 'CLOSED', tradingsymbol: 'CLOSED-OLDER', display_name: 'CLOSED-OLDER', underlying: 'CLOSED-OLDER',
  option_type: 'CE', kind: 'OPTION', exchange: 'NFO', product: 'MIS', side: 'BUY', entry_at: at('09:10:00'),
  exit_at: at('09:20:00'), entry_price: 100, exit_price: 101, quantity: 30, lots: 1, lot_size: 30, net_pnl: 30,
};
const expired = {
  ...closed, id: 'EXPIRED', status: 'EXPIRED', tradingsymbol: 'EXPIRED-NEWER', display_name: 'EXPIRED-NEWER',
  underlying: 'EXPIRED-NEWER', exit_at: undefined, expired_at: at('09:30:00'),
};

async function mockBackends(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  const base = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(u)) return route.fallback();
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({
    as_of: now.toISOString(), items: [open('OLDER', 'OPEN-OLDER', '09:40:00'), open('NEWER', 'OPEN-NEWER', '09:55:00')],
    day: {realised: 0, unrealised: 60, open_legs: 2}, sync: {last_sync_status: 'OK', market: 'OPEN'},
  })));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [closed, expired]})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'LIVE', label: 'live (simulated)'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({enforcement: 'ADVISORY', blocking: false, legs: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/session/mode*', route => route.fulfill(json({mode: 'LIVE', session: 'ACTIVE', trading_day: true, calendar_verified: true, label: 'LIVE'})));
  await page.route('**/broker/kite/status*', route => route.fulfill(json({connected: true, hasCredentials: true})));
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json({indices: []})));
  await page.route('**/data-sources*', route => route.fulfill(json({selection: {market_data: 'KITE'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/settings-overview*', route => route.fulfill(json({settings: []})));
}

// T-1394 port (spec 6.3): the list is "Open now · money at risk first" (equal risk keeps newest first), then "Closed today
// · newest first"; trades closed on earlier days are on Trades › History. Kept: open rows newest first (both carry the same
// risk here), closed and expired rows never mixed into the open rows and listed newest exit first. Replaced: the collapsed
// History group (closed today is its own always-open section; earlier days are the History tab).
test('T-1013 live trades show newest open first and closed/expired only in their own closed section', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(now);
  await mockBackends(page);
  await page.goto('/personal-trades');

  const liveRows = page.locator('[data-testid="lane-open"] [data-testid="trade-row"]');
  await expect(liveRows).toHaveCount(2, {timeout: 30_000});
  await expect(liveRows.nth(0)).toContainText('OPEN-NEWER');
  await expect(liveRows.nth(1)).toContainText('OPEN-OLDER');
  await expect(page.getByTestId('lane-open')).not.toContainText(/CLOSED-OLDER|EXPIRED-NEWER/);

  const closedRows = page.locator('[data-testid="lane-closed-today"] [data-testid="trade-row"]');
  await expect(closedRows).toHaveCount(2);
  await expect(closedRows.nth(0)).toContainText('EXPIRED-NEWER');
  await expect(closedRows.nth(1)).toContainText('CLOSED-OLDER');
  await expect(page.getByTestId('history-link')).toContainText('History (0)');
});
