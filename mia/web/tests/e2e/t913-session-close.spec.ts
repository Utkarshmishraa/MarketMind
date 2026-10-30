import {test, expect} from './support/test';

// T-913: the client names the session close from the session schedule (config/session_schedule.yaml, era NSE-CAS-2026-08:
// F&O to 15:40, the cash closing auction to 15:35), never a constant 15:30. Mocked backends, fixed clock; the schedule and
// holiday calendar are MIA's real files, served as the Orchestrator's config/context answer (T-1208: the generated fixture
// the e2e safety net serves).
// Old behaviour: the Kite pill read "closed · last 15:30", the retired v1 header's fallback called an NSE holiday "Session hours",
// and Portfolio stopped streaming prices at 15:30 although options trade to 15:40.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

// The session words and close time are covered by tests/t913-session-schedule.test.jsx.

test('T-913 Portfolio keeps streaming holding prices at 15:35 (the F&O session runs to 15:40)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T15:35:00+05:30'));
  const manualRows = [
    {id: 'h1', instrument: 'RELIANCE', qty: 2, avgCost: 100, invested: 200, ltp: 110, curVal: 220, pnl: 20, netChg: 10, dayChg: 0.5},
  ];
  await page.route('**/zerodha/holdings/manual', route => route.fulfill(json({
    rows: manualRows, count: manualRows.length, source: 'manual-store', updatedAt: null, migratedAt: null, rupees: true,
  })));
  await page.route('**/broker/kite/status*', route => route.fulfill(json({connected: false})));
  const stream = page.waitForRequest(r => r.url().includes('/zerodha/prices/stream'), {timeout: 30_000});
  await page.goto('/portfolio');
  const req = await stream;                                               // old code: no stream after 15:30
  expect(new URL(req.url()).searchParams.get('symbols')).toBe('RELIANCE');
});
