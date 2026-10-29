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

// T-1645 (the old Desk's strip pill, T-978, tests/e2e/t978-backtest-freshness-ui.cjs): when last night's backtest run did
// not finish, the Desk says the results are not current, with the date and the reason; nothing while they are current.
// Fails on the old React Desk: it had no such line, so old backtest evidence looked current.
// T-2079: the Backtest page's words (lib/ui-core/backtest-status.js), with the reason in the line itself
for (const [state, text] of [['STALE', '⚠ Backtest results are from 15 Oct: the after-close run did not finish'], ['UNAVAILABLE', /^⚠ Backtest results not available: no gate cache/]] as const) {
  test(`backtest results ${state}: one warning line "${text}" with the reason as its title`, async ({page}) => {
    await fetch(`${fx.base}/__fixture/backtest?state=${state}`);
    try {
      await openNew(page, fx);
      await readyNew(page);
      const line = page.getByTestId('desk-state-backtest');
      await expect(line).toHaveText(text);
      await expect(line).toHaveAttribute('data-tone', 'warn');
      await expect(line).toHaveAttribute('title', state === 'STALE' ? /^Backtest results are from Thu 15 Oct 2026; last night's run did not finish/ : /^Backtest results unavailable: no gate cache/);
    } finally { await fetch(`${fx.base}/__fixture/backtest?state=CURRENT`); }
  });
}
// T-1645 (the old Desk's "Alerts AMBER 7/10m" pill): an amber / red alert load is one line; green says nothing
test('alert load amber: one warning line with the window and the flood threshold; green: none', async ({page}) => {
  const amber = {...fx.snapshot, alert_stats: {level: 'amber', current_window: 7, window_minutes: 10, flood_threshold: 12}};
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? amber : undefined)});
  await readyNew(page);
  const line = page.getByTestId('desk-state-load');
  await expect(line).toHaveText('Alerts AMBER 7/10m');
  await expect(line).toHaveAttribute('data-tone', 'warn');
  await expect(line).toHaveAttribute('title', 'Alert load: 7 alerts in the last 10 minutes (amber); flood mode groups ACTION alerts by type above 12');
});

test('backtest results current: no backtest line', async ({page}) => {
  const policy = page.waitForResponse(r => r.url().includes('/desk/day-policy') && r.ok());
  await openNew(page, fx);
  await readyNew(page);
  await policy;
  await expect(page.locator('[data-testid="react-desk"] [data-testid="desk-row"]').first()).toBeVisible();
  await expect(page.getByTestId('desk-state-backtest')).toHaveCount(0);
});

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
