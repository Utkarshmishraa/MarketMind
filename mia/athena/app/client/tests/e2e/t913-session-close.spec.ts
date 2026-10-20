import {test, expect, type Page} from './support/test';

// T-913: the client names the session close from the session schedule (config/session_schedule.yaml, era NSE-CAS-2026-08:
// F&O to 15:40, the cash closing auction to 15:35), never a constant 15:30. Mocked backends, fixed clock; the schedule and
// holiday calendar are MIA's real files, served by this client's own /api/shell/context route.
// Old behaviour: the Kite pill read "closed · last 15:30", the header's fallback called an NSE holiday "Session hours",
// and Portfolio stopped streaming prices at 15:30 although options trade to 15:40.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockStrip(page: Page, session: unknown) {
  if (session) await page.route('**/session/mode*', route => route.fulfill(json(session)));
  await page.route('**/broker/kite/status*', route => route.fulfill(json({connected: true, hasCredentials: true, tokenExpired: false, tokenUnverified: false})));
  await page.route('**/api/market/indices*', route => route.fulfill(json({indices: [{symbol: 'NIFTY 50', timestamp: '2026-10-08T15:40:00+05:30'}]})));
}

test('T-913 after the close the Kite pill names the schedule\'s F&O close (15:40), not 15:30', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T16:05:00+05:30'));   // Thursday, a trading day, after the F&O close
  await mockStrip(page, {mode: 'CLOSED', session: 'POST_MARKET', trading_day: true, calendar_verified: true, label: 'Market closed'});
  await page.goto('/system-links');
  const kite = page.getByTestId('shell-header-status').locator('[data-chip="kite"]');
  await expect(kite).toHaveAttribute('aria-label', 'Kite logged in · closed · last 15:40', {timeout: 30_000});
  await expect(kite).toHaveAttribute('data-tone', 'info');                 // muted, never an amber stale age
  await expect(page.getByTestId('shell-header-status')).not.toContainText('15:30');
});

test('T-913 the classic header\'s fallback reads the holiday calendar, not a weekday clock', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-20T11:00:00+05:30'));   // Tuesday, an NSE holiday (market_calendar.json)
  await mockStrip(page, null);                                            // the Orchestrator calendar is unreachable (503)
  await page.goto('/system-links?shell=v1');
  const chip = page.locator('.statusbar [data-chip="session"]');
  await expect(chip).toHaveText('Holiday', {timeout: 30_000});
  await expect(chip).toHaveAttribute('title', /session schedule and holiday calendar/);
});

test('T-913 Portfolio keeps streaming holding prices at 15:35 (the F&O session runs to 15:40)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T15:35:00+05:30'));
  await page.addInitScript(() => localStorage.setItem('athena_portfolio_holdings', JSON.stringify([
    {id: 'h1', instrument: 'RELIANCE', qty: 2, avgCost: 100, invested: 200, ltp: 110, curVal: 220, pnl: 20, netChg: 10, dayChg: 0.5},
  ])));
  await page.route('**/broker/kite/status*', route => route.fulfill(json({connected: false})));
  const stream = page.waitForRequest(r => r.url().includes('/zerodha/prices/stream'), {timeout: 30_000});
  await page.goto('/portfolio');
  const req = await stream;                                               // old code: no stream after 15:30
  expect(new URL(req.url()).searchParams.get('symbols')).toBe('RELIANCE');
});
