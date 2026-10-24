import {test, expect} from './support/test';
import {ALL_CARDS_VIEWPORT, MONITOR, expectDrawnOrInMore, mockBackends} from './support/dashboard-fixtures';
import {mockOptions} from './support/sweep-pages';
import * as F from '../market-insight-fixtures.js';

// T-1086 (live Sat 24 Oct 2026, production 387f5b60): with the Kite login expired the Dashboard's NIFTY 50 / NIFTY BANK
// cards said "Not available: Kite session expired" and Options "At the money" said "Not available", while /chart showed
// Friday's session from cached candles. The market-data service now answers off-market from the last completed session
// (labelled KITE_LAST_SESSION; the Orchestrator relays it as DELAYED "Market closed: last session's values"). SIMULATED
// payloads in that shape, fixed clock (Saturday). Fails on the old page: the cards had no "last session · Fri 23 Oct"
// label and no close line, the ATM tile no "last session".
// FUNCTIONAL: each index card shows Friday's close and move with its session day. UX: the trader sees at once that the
// figure is the last session's (labelled, not live), not a fault.
const SATURDAY = '2026-10-24T12:00:00+05:30';
const FRIDAY_CLOSE = '2026-10-23T15:30:00+05:30';
const row = (symbol: string, name: string, close: number, prev: number) => {
  const change = Number((close - prev).toFixed(2));
  const pct = Number((change / prev * 100).toFixed(2));
  return {symbol, name, last: close, change, percent_change: pct, previous_close: prev, open: null, high: null, low: null,
    timestamp: FRIDAY_CLOSE, source: 'KITE_LAST_SESSION', last_session_reason: null,
    last_session: {date: '2026-10-23', close, change, change_pct: pct, previous_date: '2026-10-22', previous_close: prev,
      source: 'KITE_DAILY_CANDLES_HELD'}};
};
const LAST_SESSION = {source: 'KITE_LAST_SESSION', provider: 'KITE',
  indices: [row('NIFTY', 'NIFTY 50', 22600, 22735.4), row('BANKNIFTY', 'NIFTY BANK', 51210.5, 51388.2)],
  orchestrator: {status: 'DELAYED', observed_at: FRIDAY_CLOSE, feed: 'INSIGHT_DATA', note: "Market closed: last session's values"}};

test('T-1086 Saturday, Kite logged out: the index cards show Friday\'s close, labelled last session', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(SATURDAY));
  await mockBackends(page, MONITOR);
  await page.route('**/mia-backend/orchestrator/api/market/indices*', r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(LAST_SESSION)}));
  await page.goto('/dashboard');
  const nifty = page.locator('[data-card="n50"]');
  await expect(nifty).toContainText('last session · Fri 23 Oct', {timeout: 30_000});
  await expect(nifty.getByTestId('index-last-close')).toHaveText('Close 22,600.00 · −135.40 (▼ −0.60%) vs previous close');   // T-1755: the basis in words
  await expect(nifty).not.toContainText('Not available');
  // T-1765: with the heatmap centred NIFTY BANK may be listed under More at 1366; it is checked where it is drawn
  await expectDrawnOrInMore(page, ['bank']);
  await page.setViewportSize(ALL_CARDS_VIEWPORT);
  const bank = page.locator('[data-card="bank"]');
  await expect(bank).toContainText('last session · Fri 23 Oct');
  await expect(bank.getByTestId('index-last-close')).toContainText('Close 51,210.50');
});

test('T-1086 Saturday, Kite logged out: Options At the money is the last session\'s, labelled', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(SATURDAY));
  await mockOptions(page);
  const closed = {...F.OPEN, session_state: 'WEEKEND CLOSED', is_market_open: false, current_date_ist: '2026-10-24'};
  await page.route('**/api/market-insight/market/session*', r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(closed)}));
  const oi = {symbol: 'NIFTY', spot_price: null, atm_strike: 22600, pcr: null, pcr_atm_5: null, max_pain: null, walls: {}, pressure: {},
    straddle: {}, timeline: [], strike_comparison: [], expiry: null, source: 'KITE_LAST_SESSION', provider: 'KITE',
    timestamp: '2026-10-23T15:29:00+05:30', oi_change_status: null, live_error: 'Kite rejected the access token',
    last_session: {date: '2026-10-23', timestamp: '2026-10-23T15:29:00+05:30', expiry: null, atm_strike: 22600, strike_comparison: []}};
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(oi)}));
  await page.goto('/market-insight');
  const atm = page.locator('[data-kpi="atm"]');
  await expect(atm).toContainText('22600', {timeout: 30_000});
  await expect(atm.locator('.ui-kpi-change')).toHaveText('last session');
  await atm.click();
  await expect(page.locator('.ui-drawer[data-open="true"]')).toContainText('last session, Fri 23 Oct');   // the drawer's fact format
});
