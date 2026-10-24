import {test, expect} from './support/test';
import {type DeskFixture, T0, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1607 (2): the React Desk reads through the app's ONE client data layer and keeps the last answer through a failed
// refresh, as the old Desk does (desk-v2.js sub: data.monitor stays, "Orchestrator DOWN · rows as of HH:MM · retrying";
// desk-watch.js: "NIFTY bias: last answer (refresh failed)"). Fails on the old React Desk: its /monitor read was the
// Desk's own query (same-origin /api/orchestrator, not the shared monitorDesk dataset), a failed refresh with rows on
// screen hid the failure (monitorError null while rows existed) and a failed /desk/watch read dropped the last answer.
// SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

test('a failed refresh keeps the last rows marked "Orchestrator DOWN · rows as of", and the NIFTY side says "last answer (refresh failed)"', async ({page}) => {
  const monitorUrls: string[] = [];
  page.on('request', r => { if (/\/monitor\?mode=live&view=desk/.test(r.url())) monitorUrls.push(new URL(r.url()).pathname); });
  await openNew(page, fx);
  await readyNew(page);
  // the Desk's list read is the shared monitorDesk dataset (hooks/query-core DATASETS), the same cache entry as the Charts list
  expect(monitorUrls).toContain('/mia-backend/orchestrator/api/orchestrator/monitor');
  const rows = page.locator('[data-testid="react-desk"] [data-testid="desk-row"]');
  const before = await rows.count();
  expect(before).toBeGreaterThan(3);
  await expect(page.getByTestId('desk-monitor-down')).toHaveCount(0);

  // the Orchestrator stops answering /monitor and /desk/watch; the shell's Refresh re-reads (a later clock: no cached answer)
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor?*', route => route.fulfill({status: 503, contentType: 'application/json', body: '{"detail":"down"}'}));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/desk/watch', route => route.fulfill({status: 503, contentType: 'application/json', body: '{"detail":"down"}'}));
  await page.clock.setFixedTime(new Date(T0 + 60_000));
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('mia-refresh', {detail: {source: 'spec', at: Date.now()}})));

  const down = page.getByTestId('desk-monitor-down');
  await expect(down).toHaveText(/^Orchestrator DOWN · rows as of (\d\d:\d\d|UNKNOWN) · retrying$/);
  await expect(down).toHaveAttribute('title', /Orchestrator not answering \(.+\); retrying\. Rows are the last known/);
  await expect(rows).toHaveCount(before);   // the last rows stay, never blanked

  await page.locator('[data-testid="react-desk"] [data-kpi="nifty"]').click();
  const bias = page.locator('.ui-drawer[data-open="true"] [data-testid="nifty-bias"]');
  await expect(bias).toContainText('NIFTY bias: last answer (refresh failed)');
});
