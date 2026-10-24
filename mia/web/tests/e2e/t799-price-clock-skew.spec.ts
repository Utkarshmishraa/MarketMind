import {test, expect} from './support/test';

// SIMULATED quote from a source clock six seconds ahead. No live services.
test('T-799 future source prices show zero age with an explicit skew title', async ({page}) => {
  const AT = '2026-10-15T07:00:00Z';
  const FUTURE = '2026-10-15T07:00:06Z';
  await page.clock.setFixedTime(new Date(AT));
  const position = {id: 'skew-fixture', status: 'OPEN', tradingsymbol: 'NIFTY26O1922900CE', display_name: 'NIFTY CE (SIMULATED)',
    kind: 'OPTION', underlying: 'NIFTY', side: 'BUY', quantity: 65, lot_size: 65, avg_price: 100, ltp: 101, pnl: 65,
    opened_at: '2026-10-15T06:00:00Z', price_source: 'KITE_WS_TICK', price_state: 'live', price_at: FUTURE,
    levels: {status: 'UNAVAILABLE', targets: []}, risk_now: {}, events: []};
  await page.route('**/*', route => {
    const p = new URL(route.request().url()).pathname;
    if (!p.includes('/mia-backend/') && !p.startsWith('/api/')) return route.continue();
    if (p.endsWith('/personal/positions')) return route.fulfill({json: {as_of: AT, items: [position],
      sync: {last_sync_status: 'OK', last_sync_at: AT}, quote: {state: 'LIVE', stream: {connected: true}}}});
    if (p.endsWith('/personal/prices')) return route.fulfill({json: {as_of: AT, items: [
      {id: position.id, ltp: 101, pnl: 65, source: 'KITE_WS_TICK', price_state: 'live', price_at: FUTURE, age_seconds: -6, delayed: false}],
      quote: {state: 'LIVE', label: 'live · Kite stream', stream: {connected: true}}}});
    if (p.endsWith('/kite/status')) return route.fulfill({json: {connected: true, hasCredentials: true}});
    if (p.endsWith('/session/mode')) return route.fulfill({json: {mode: 'LIVE', calendar_verified: true, schedule: {verified: true}}});
    return route.fulfill({json: {items: [], settings: []}});
  });
  await page.goto('/personal-trades');
  const prices = page.getByTestId('live-prices');
  await expect(prices).toContainText('Prices: live · Kite stream · 0 s');
  await expect(prices).toHaveAttribute('title', 'source clock ahead of this PC by 6 s');
  // T-1720: the row says the Tracker's word (live), never a negative age
  await expect(page.getByTestId('trade-row')).toContainText(/Premium 101\.00 · live\b/);
  // T-1394 port: the row is one button whose title joins its lines (name · sub · price title · spot title); the skew
  // explanation is in that title instead of on the age span itself
  await expect(page.getByTestId('trade-row')).toHaveAttribute('title', /source clock ahead of this PC by 6 s/);
  await expect(prices).not.toContainText('-6');
});
