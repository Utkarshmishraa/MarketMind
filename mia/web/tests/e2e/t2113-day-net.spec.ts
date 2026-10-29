import {test, expect} from './support/test';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {NOW, POSITIONS, mockTrades} from './support/trades-fixtures';

// T-2113 (owner 28 Oct 2026: "My day net is showing wrong values"): Dashboard "My day, net" and Trades "Net today" show
// the Tracker's ONE day net (day.day_net: closed + open at the latest price - charges paid today), the same digits on
// both pages, with its own as-of; a stale figure shows STALE. SIMULATED backends, fixed clock, the anonymised 28 Oct
// shape (1 closed leg -2,472.37 net, 3 open legs -10,822.50, charges paid today 171.14). Fails on the old pages: they
// summed the closed legs only and showed -₹2,472.
// V2 (owner 29 Oct): the headline is each leg from its own entry (-10,859.75) - charges; the M2M move apart (m2m)
const dayNet = (asOf: string, extra: Record<string, unknown> = {}) => ({version: 'DAY_NET_V2', date: '2026-10-28', value: -11030.89,
  gross: -10859.75, closed_gross: -2400, open_gross: -8459.75, m2m: {label: "today's move from the previous close", gross: -13222.5, reason: null}, charges: 171.14, charges_closed: 72.37, charges_open: 98.77, legs: 4,
  open_legs: 3, reason: null, as_of: asOf, stale: false, state: 'LIVE', label: 'live', source: 'Trade Tracker fills (fixture)', ...extra});
const day28 = (dn: unknown) => ({trades: 1, wins: 0, losses: 1, open_legs: 3, entries_today: 2, realised: -2400, unrealised: -10822.5,
  closed_gross: -2400, costs: 72.37, closed_net: -2472.37, day_net: dn});
const monitor = (dn: unknown) => ({...MONITOR, closed_today: {...MONITOR.closed_today, day: day28(dn)}});

test('T-2113 Dashboard and Trades show the same day net incl. open trades, never the closed-only sum', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, monitor(dayNet(AT)) as unknown as typeof MONITOR, PREMARKET_PLAN, AT);
  await page.goto('/dashboard');
  const tile = page.locator('[data-kpi="day"]');
  await expect(tile.locator('.ui-kpi-value')).toHaveText('−₹11,031', {timeout: 40_000});
  await expect(tile).not.toContainText('2,472');
  await tile.click();
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('day-net-parts'))
    .toHaveText('Day net −₹11,030.89 = Kite positions P&L −Rs 10,860 (closed −Rs 2,400, open −Rs 8,460) − charges Rs 171 paid today (live)');
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('day-net-m2m'))
    .toHaveText("Today's move from the previous close: −Rs 13,223 before charges (not the day net)");
});

test('T-2113 Trades Net today is the same day net with its parts in the drawer', async ({page}) => {
  const asOf = new Date(NOW.getTime() - 5000).toISOString();
  await mockTrades(page, {positions: {...POSITIONS, day: {...POSITIONS.day, ...day28(dayNet(asOf))}}});
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/personal-trades');
  const net = page.locator('[data-kpi="net"]');
  await expect(net.locator('.ui-kpi-value')).toHaveText('−₹11,031', {timeout: 40_000});
  await net.click();
  const detail = page.locator('.ui-drawer[data-open="true"]').getByTestId('net-today-detail');
  await expect(detail).toContainText('Charges paid today: Rs 171');
  await expect(detail.getByTestId('net-today-asof')).toContainText('live');
});

test('T-2113 a stale day net says STALE on both pages', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  const stale = dayNet(AT, {stale: true, state: 'STALE', label: 'stale · price older than 30 s on IDXA NOV 22500 CE'});
  await mockBackends(page, monitor(stale) as unknown as typeof MONITOR, PREMARKET_PLAN, AT);
  await page.goto('/dashboard');
  const tile = page.locator('[data-kpi="day"]');
  await expect(tile.locator('.ui-kpi-value')).toHaveText('−₹11,031', {timeout: 40_000});
  await expect(tile).toHaveAttribute('data-age', 'stale');
  await expect(tile.locator('.ui-kpi-age')).toContainText('STALE');
});

test('T-2113 live 29 Oct 03:20: off-market Trades shows the 28 Oct closing day net with its date, not "Not available"', async ({page}) => {
  // the fixed Tracker's night answer: the calendar day block of the 29th (0 trades) carrying the 28th's kept figure
  const asOf = new Date(NOW.getTime() - 3600_000).toISOString();
  const kept = dayNet(asOf, {state: 'MARKET_CLOSED', label: 'Closed · 28 Oct', session: '2026-10-28', kept: true});
  await mockTrades(page, {positions: {...POSITIONS, day: {...POSITIONS.day, ...day28(kept), trades: 0}}});
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/personal-trades');
  const net = page.locator('[data-kpi="net"]');
  await expect(net.locator('.ui-kpi-value')).toHaveText('−₹11,031', {timeout: 40_000});
  await expect(net.locator('.ui-kpi-change')).toHaveText('Closed · 28 Oct');
  await expect(net).not.toContainText('Not available');
});
