import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1607 (8): ONE test-mode gate for the whole client (desk-format.js testGate; lib/test-mode.js no longer has its own),
// read through hooks/useTestMode by the React Desk and every page. In the live session the Desk's TEST switch is disabled
// with the server's reason; a failed /test-mode read closes it (live data only), never the last "available". The source
// rule (one gate, no copy) is checked by tests/dummy-data-gate.test.js. SIMULATED fixture, fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const LIVE = {enabled: true, active: false, available: false, market_live: true, reason: 'MARKET_SESSION_LIVE',
  disabled_reason: 'TEST data is off while the market session is live (pre-open to the F&O close, or an unverified session). It switches on again after the close.',
  label: 'TEST / HISTORICAL REPLAY', market_session: 'ACTIVE'};

test('in session: the TEST switch is disabled and says why (the one gate)', async ({page}) => {
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/test-mode') ? LIVE : undefined)});
  await readyNew(page);
  const btn = page.getByTestId('desk-test-switch').getByRole('button', {name: 'TEST data'});
  await expect(btn).toBeDisabled();
  await expect(btn).toHaveAttribute('title', LIVE.disabled_reason);
});

test('a failed /test-mode read closes the gate: TEST never offered on a stale "available"', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const sw = page.getByTestId('desk-test-switch');
  await expect(sw.getByRole('button', {name: 'TEST data'})).toBeEnabled();   // the fixture is outside the session for TEST
  await page.route('**/mia-backend/orchestrator/api/orchestrator/test-mode', route => route.fulfill({status: 503, contentType: 'application/json', body: '{"detail":"down"}'}));
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('mia-refresh', {detail: {source: 'spec', at: Date.now()}})));
  // without a status the switch is not offered at all (enabled unknown) and TEST is never on
  await expect(sw).toHaveCount(0);
  await expect(page.getByTestId('react-desk')).not.toHaveAttribute('data-test', 'true');
});

// Off-market the /test-mode read polls every 15 min (5d8158f8, lib/poll-cadence), so a toggle in this browser re-reads it
// at once: the gate closed since the last poll, so TEST falls back to live data immediately. Old code: TEST stayed on with
// the stale "available" until the next poll. No clock advance, no refresh event.
test('turning TEST on re-reads the gate at once and acts on the fresh answer', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const btn = page.getByTestId('desk-test-switch').getByRole('button', {name: 'TEST data'});
  await expect(btn).toBeEnabled();
  let reads = 0;
  await page.route('**/mia-backend/orchestrator/api/orchestrator/test-mode', route => {
    reads += 1;
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(LIVE)});
  });
  await btn.click();
  await expect.poll(() => reads).toBeGreaterThan(0);
  await expect(btn).toBeDisabled();
  await expect(btn).toHaveAttribute('title', LIVE.disabled_reason);
  await expect(page.getByTestId('react-desk')).not.toHaveAttribute('data-test', 'true');
  await expect(page.getByTestId('desk-test-banner')).toHaveCount(0);
});
