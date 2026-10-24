import {test, expect, type Page} from './support/test';
import {configContextFixture, isConfigContext} from './support/config-context';
import {type DeskFixture, T0, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1607 (9): the last Review sections of the old Desk in the React Desk (/orchestrator; ?desk=new until T-1645), on the shared
// desk-review.js views: TEST runs (run the replay, its report, Show TEST data on the desk), Day replay (a session from
// Kite candles on the app's chart, the replay time, the detail lines), Markets › the option-alert workspace (today's
// entry alerts, each opens the Contract quick view), Operations (release readiness, service health, after-close batches,
// service performance, Run performance batch) and Diagnostics › the decision audit trail. Old Desk parity for TEST runs,
// Operations and Diagnostics: t1601-react-desk-context-review.spec.ts. Fails on the old React Desk: these sections said
// "Not in the new Desk yet". SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

async function section(page: Page, id: string) {
  await page.getByTestId('desk-review-open').click();
  const review = page.getByTestId('desk-review');
  await review.locator(`nav button[data-section="${id}"]`).click();
  return review.locator(`section[data-review="${id}"]`);
}

test('every Review section is in the new Desk (none says "Not in the new Desk yet")', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await page.getByTestId('desk-review-open').click();
  const review = page.getByTestId('desk-review');
  const ids = await review.locator('nav button[data-section]').evaluateAll(ns => ns.map(n => n.getAttribute('data-section')));
  expect(ids).toEqual(expect.arrayContaining(['replay', 'test', 'markets', 'operations', 'diagnostics']));
  for (const id of ids) {
    await review.locator(`nav button[data-section="${id}"]`).click();
    await expect(review.locator(`section[data-review="${id}"]`)).not.toContainText('Not in the new Desk yet');
  }
});

test('TEST runs: run the replay (recorded sessions), its report, then Show TEST data on the desk turns TEST on', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const sec = await section(page, 'test');
  await expect(sec).toContainText('enabled · active · TEST / HISTORICAL REPLAY (SIMULATED)');
  await expect(sec).toContainText('Last replay report (TEST DATA)');
  await expect(sec).toContainText('Reference alerts reproduced');
  await sec.getByTestId('test-run').click();
  await expect(sec.locator('[role="status"]')).toHaveText('Replay finished: TEST data only, never forwarded. Press "Show TEST data on the desk".');
  await expect.poll(() => fx.posts.some(p => p.path === '/api/orchestrator/replay/ideas')).toBe(true);
  await sec.getByTestId('test-show').click();
  await expect(page.getByTestId('react-desk')).toHaveAttribute('data-test', 'true');
});

test('Day replay: nothing loads by itself; Load draws the session, the replay time moves the detail lines', async ({page}) => {
  const posts: string[] = [];
  page.on('request', r => { if (r.method() === 'POST' && r.url().includes('/replay/kite')) posts.push(String(r.postDataJSON()?.session_date)); });
  // G10 #3: the offered session comes from the served exchange days (config/context schedule.session_days), so serve them
  const schedule = configContextFixture().schedule;
  await openNew(page, fx, {override: u => (isConfigContext(u) ? {staleSeconds: 60, schedule} : undefined)});
  await readyNew(page);
  const sec = await section(page, 'replay');
  await expect(sec.getByTestId('replay-summary')).toHaveText('Pick a session date and press "Load session from Kite". The chart opens then (on demand); nothing loads by itself.');
  expect(posts).toEqual([]);
  const before = new Date(T0 - 86400000);
  while ([0, 6].includes(before.getUTCDay())) before.setUTCDate(before.getUTCDate() - 1);
  await expect(sec.getByLabel('Session date')).toHaveValue(before.toISOString().slice(0, 10));   // the weekday before the fixture's day
  await sec.getByLabel('Session date').fill('2026-10-23');
  await sec.getByTestId('replay-load').click();
  await expect(sec.getByTestId('replay-summary')).toContainText('2026-10-23 · 4 candles · 1 recorded alerts');
  expect(posts).toEqual(['2026-10-23']);
  await expect(sec.getByTestId('replay-chart')).toBeVisible();
  await expect(sec.getByTestId('replay-detail')).toContainText('NIFTY 25108');   // the last bar (spot = open + 2)
  await sec.getByLabel('Replay time').fill('1');
  await expect(sec.getByTestId('replay-detail')).toContainText('NIFTY 25104');
  await expect(sec.getByTestId('replay-detail')).toContainText('Missing evidence: SIMULATED option history');
});

// T-1645: the old replay chart's indicator overlays (dashboard.js MIA_OVERLAYS toggles) on the React Desk's replay chart,
// from the app's one indicator catalogue. Fails on the old React Desk: the replay chart drew no overlay and had no toggles.
test('Day replay: the chart overlays (EMAs, VWAP, Bollinger) switch on and off on the replayed bars', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const sec = await section(page, 'replay');
  await sec.getByLabel('Session date').fill('2026-10-23');
  await sec.getByTestId('replay-load').click();
  await expect(sec.getByTestId('replay-chart')).toBeVisible();
  const toggles = sec.getByTestId('replay-overlays').locator('input[type="checkbox"]');
  expect(await toggles.evaluateAll(ns => ns.map(n => n.getAttribute('data-overlay')))).toEqual(['ema9', 'ema20', 'ema50', 'ema200', 'vwap', 'bb']);
  const drawn = sec.getByTestId('replay-chart').locator('[data-overlays]').first();
  await expect(drawn).not.toHaveAttribute('data-overlays', '0');   // the catalogue's defaults are on
  for (const box of await toggles.all()) await box.uncheck();
  await expect(drawn).toHaveAttribute('data-overlays', '0');
  await sec.getByTestId('replay-overlays').locator('input[data-overlay="ema20"]').check();
  await expect(drawn).toHaveAttribute('data-overlays', '1');
});

test('Markets: today\'s entry alerts with their contract and levels; Quick view opens the app\'s chart', async ({page}) => {
  await fetch(`${fx.base}/__fixture/entries?on=1`);
  try {
    await openNew(page, fx);
    await readyNew(page);
    const sec = await section(page, 'markets');
    const entry = sec.getByTestId('entry-alert');
    await expect(entry).toHaveCount(1);   // the CONTEXT row is not an entry alert
    await expect(entry).toContainText('PAPER · ALERT_CE · NIFTY26OCT25200CE');
    await expect(entry).toContainText('NIFTY trigger: 25210 | Underlying invalidation: 25120 | CE · strike 25200 · expiry 2026-10-28');
    await entry.getByRole('button', {name: 'Quick view'}).click();
    await expect(page.locator('.ui-drawer[data-drawer="quick-view"] [data-testid="quick-view"]')).toHaveAttribute('data-symbol', /NIFTY26OCT25200CE/);
  } finally { await fetch(`${fx.base}/__fixture/entries?on=0`); }
});

test('Operations: release gates, service health, batches and performance; Run performance batch posts once', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const sec = await section(page, 'operations');
  await expect(sec).toContainText('SHADOW observation: OBSERVING · SIMULATED observation');
  await expect(sec.getByTestId('release-gates')).toContainText('Blocked: SESSION SIGN OFF — SIMULATED owner sign-off missing');
  await expect(sec).toContainText('Service health');
  await expect(sec.getByTestId('batch-health')).toContainText('WARNING · SIMULATED bhavcopy');
  await expect(sec.getByTestId('service-performance')).toContainText('decisions · UP · probe 12ms · RAM 100MB');
  await expect(sec.getByTestId('service-performance')).toContainText('notifier · not deployed');
  await sec.getByTestId('ops-batch').click();
  await expect.poll(() => fx.posts.filter(p => p.path === '/api/operations/batch').length).toBe(1);
});

test('Diagnostics: the decision audit trail (newest first, CONTEXT in words)', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const sec = await section(page, 'diagnostics');
  const rows = sec.getByTestId('audit-trail').locator('tbody tr');
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText('CONTEXT ONLY');
  await expect(rows.nth(0)).toContainText('SIMULATED EMA stack bullish · SIMULATED above VWAP');
  await expect(rows.nth(1)).toContainText('YES');
});
