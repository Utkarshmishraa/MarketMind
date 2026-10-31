import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-2516: the Desk items of the T-1394 feature inventory that show only in their own state (DESK-09, 10, 13, 21, 28, 31)
// were proved by specs the 30 Oct Playwright slimming deleted (t1607-react-desk-reads, t1601-react-desk-part-b,
// t1607-react-desk-alert-kinds, t1607-react-desk-suites). One slim check per item, each in the state that shows it and,
// where the item is a warning, the normal state that hides it. SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed
// clock 11:30 IST. The keyboard (DESK-42) stays in t1607-react-desk-keys.spec.ts.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const isDeskMonitor = (u: URL) => u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk';
type Snapshot = DeskFixture['snapshot'] & {closed_today: {day: Record<string, unknown>}};

test('DESK-10 alert load: amber is one warning line with the window and the flood threshold; green says nothing', async ({page}) => {
  const amber = {...fx.snapshot, alert_stats: {level: 'amber', current_window: 7, window_minutes: 10, flood_threshold: 12}};
  await openNew(page, fx, {override: u => (isDeskMonitor(u) ? amber : undefined)});
  await readyNew(page);
  const line = page.getByTestId('desk-state-load');
  await expect(line).toHaveText('Alerts AMBER 7/10m');
  await expect(line).toHaveAttribute('data-tone', 'warn');
  await expect(line).toHaveAttribute('title', 'Alert load: 7 alerts in the last 10 minutes (amber); flood mode groups ACTION alerts by type above 12');

  await openNew(page, fx);   // the fixture's load is green
  await readyNew(page);
  await expect(page.getByTestId('desk-state-load')).toHaveCount(0);
});

test('DESK-09 advisory entries: once the advisory count is reached, one warning line "Entries n/limit !"; before it, none', async ({page}) => {
  const snap = fx.snapshot as Snapshot;
  const at = (reached: boolean) => ({...snap, closed_today: {...snap.closed_today, day: {...snap.closed_today.day,
    entries_advisory: {limit: 10, reached, text: 'SIMULATED: 13 entries today, your advisory limit is 10', source: 'guardrails.yaml trades_per_day'}}}});
  await openNew(page, fx, {override: u => (isDeskMonitor(u) ? at(true) : undefined)});
  await readyNew(page);
  const line = page.getByTestId('desk-state-entries');
  await expect(line).toHaveText('Entries 13/10 !');
  await expect(line).toHaveAttribute('data-tone', 'warn');
  await expect(line).toHaveAttribute('title', /^SIMULATED: 13 entries today, your advisory limit is 10 .*nothing is blocked/);

  await openNew(page, fx, {override: u => (isDeskMonitor(u) ? at(false) : undefined)});
  await readyNew(page);
  await expect(page.getByTestId('desk-state-entries')).toHaveCount(0);
});

// T-2507 (design 8.1): backtest freshness moved from a Desk banner to each idea's Past results chip
test('DESK-13 backtest freshness: when last night\'s run did not finish, an idea\'s Past results chip says "not current"', async ({page}) => {
  await fetch(`${fx.base}/__fixture/backtest?state=STALE`);
  try {
    await openNew(page, fx);
    await readyNew(page);
    await selectNew(page, 'q:25100');
    const chip = page.locator('[data-testid="desk-case"] [data-field="past-results"]');
    await expect(chip).toHaveAttribute('data-stale', 'true');
    await expect(chip).toHaveText(/ · not current$/);
  } finally { await fetch(`${fx.base}/__fixture/backtest?state=CURRENT`); }
  await openNew(page, fx);
  await readyNew(page);
  await selectNew(page, 'q:25100');
  const chip = page.locator('[data-testid="desk-case"] [data-field="past-results"]');
  await expect(chip).toBeVisible();
  await expect(chip).not.toHaveText(/not current/);
  await expect(chip).not.toHaveAttribute('data-stale', 'true');
});

test('DESK-21 a read-only screen (phone or LAN): the case says READ-ONLY and offers no decision', async ({page}) => {
  await openNew(page, fx, {shell: {machine: {readOnly: true}}});
  await readyNew(page);
  await selectNew(page, 'q:25100');
  const kase = page.getByTestId('desk-case');
  await expect(kase.getByText('READ-ONLY', {exact: true})).toBeVisible();
  await expect(kase.getByRole('button', {name: /^(Approve|Monitor this idea|Reject|Acknowledge)/})).toHaveCount(0);
});

test('DESK-28 flood: one line "Flood mode · n alerts grouped · show" over the case; its click lists the alerts in the drawer', async ({page}) => {
  await fetch(`${fx.base}/__fixture/flood?on=1`);
  const flood = await (await fetch(`${fx.base}/api/ideas/monitor?mode=live&view=desk`)).json();
  await fetch(`${fx.base}/__fixture/flood?on=0`);
  await openNew(page, fx, {override: u => (isDeskMonitor(u) ? flood : undefined)});
  await readyNew(page);
  const line = page.getByTestId('loose-alerts');
  await expect(line).toHaveText(/^Flood mode · \d+ alerts grouped · show$/);
  await line.click();
  await expect(page.locator('.ui-drawer[data-open="true"][data-drawer="desk-alerts"] [data-testid="desk-alert-line"]')).toContainText(/Flood mode/);
});

test('DESK-31 TEST data: a TEST DATA line while TEST is on, never approvable; Live removes it', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await expect(page.getByTestId('desk-test-banner')).toHaveCount(0);
  const sw = page.getByTestId('desk-test-switch');
  await sw.getByRole('button', {name: 'TEST data'}).click();
  await expect(page.getByTestId('react-desk')).toHaveAttribute('data-test', 'true');
  await expect(page.getByTestId('desk-test-banner')).toContainText(/^TEST DATA · /);
  await expect(page.locator('[data-testid="react-desk"] button', {hasText: /^(Monitor this idea|Approve)$/})).toHaveCount(0);
  await sw.getByRole('button', {name: 'Live'}).click();
  await expect(page.getByTestId('desk-test-banner')).toHaveCount(0);
});
