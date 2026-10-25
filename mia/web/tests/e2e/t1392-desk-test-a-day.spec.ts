import {test, expect, type Page} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1392 (Test a day 7/8): Desk › Review › Test a day is the one runner's screen. Pick a recorded day and run it (POST
// /test-day/runs: the jobs worker runs it in a sandbox), read the runs with their facts, then show a finished run on the
// desk: the TEST DATA line stays visible and the TEST time slider changes the queue (GET /test-day/runs/{id}/desk?at=).
// The Run button is disabled with its reason inside the change freeze and while a run waits. Fails on the old Desk:
// Review › TEST runs only ran the in-process replay (POST /replay/ideas) and the Desk had no time slider.
// SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.beforeEach(async () => { await fetch(`${fx.base}/__fixture/testday?freeze=0`); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

async function testADay(page: Page) {
  await page.getByTestId('desk-review-open').click();
  const review = page.getByTestId('desk-review');
  await review.locator('nav button[data-section="test"]').click();
  return review.locator('section[data-review="test"]');
}

test('pick a recorded day and run it: one request, then the run waits and the button says why', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const sec = await testADay(page);
  await expect(sec.getByTestId('test-day-runs')).toContainText('2026-10-22 · finished · 2 alerts · 1 watch only · vs live: same 1 · timing 1 · data gaps (see report)');
  await expect(sec.getByLabel('Recorded day')).toHaveValue('2026-10-22');
  await sec.getByLabel('Recorded day').selectOption('2026-10-21');
  await sec.getByTestId('test-day-run').click();
  await expect(sec.locator('[role="status"]')).toHaveText('Queued: the night worker starts it within a minute (never inside the change freeze).');
  expect(fx.posts.filter(p => p.path === '/api/orchestrator/test-day/runs')).toEqual([{path: '/api/orchestrator/test-day/runs', session: '2026-10-21'}]);
  await expect(sec.getByTestId('test-day-runs').locator('li').first()).toHaveText('2026-10-21 · waiting for the worker');
  await expect(sec.getByTestId('test-day-run')).toBeDisabled();
  await expect(sec.getByTestId('test-day-why')).toHaveText('One run at a time: 2026-10-21 is waiting for the worker');
});

test('inside the change freeze the Run button is disabled with its reason; nothing is sent', async ({page}) => {
  await fetch(`${fx.base}/__fixture/testday?freeze=1`);
  const before = fx.posts.length;
  await openNew(page, fx);
  await readyNew(page);
  const sec = await testADay(page);
  await expect(sec.getByTestId('test-day-run')).toBeDisabled();
  await expect(sec.getByTestId('test-day-why')).toHaveText('Runs outside 08:15–15:45 IST on trading days (the change freeze): a run is heavy');
  await expect(sec).toContainText('now (08:15–15:45 IST)');
  expect(fx.posts.length).toBe(before);
});

test('a finished run on the desk: the TEST line stays, the TEST time slider changes the queue, never approvable; Live returns', async ({page}) => {
  const reads: string[] = [];
  page.on('request', r => { const u = new URL(r.url()); if (u.pathname.endsWith('/desk') && u.pathname.includes('/test-day/runs/')) reads.push(u.searchParams.get('at') || ''); });
  await openNew(page, fx);
  await readyNew(page);
  const sec = await testADay(page);
  await sec.getByTestId('test-day-show').click();
  await page.keyboard.press('Escape');
  const desk = page.getByTestId('react-desk');
  await expect(desk).toHaveAttribute('data-test', 'true');
  const banner = page.getByTestId('desk-test-banner');
  await expect(banner).toContainText('TEST DATA · Test a day of 2026-10-22 at 09:15 IST (SIMULATED) · never forwarded, never approvable');
  const row = (id: string) => page.locator(`[data-testid="desk-row"][data-key="q:${id}"]`);
  await expect(row('TD1')).toHaveCount(0);   // 09:15: nothing received yet
  const slider = page.getByTestId('desk-test-time');
  await slider.fill('5');                    // 09:20
  await expect(banner).toContainText('at 09:20 IST');
  await expect(row('TD1')).toHaveAttribute('data-test', 'true');
  await expect(row('TD2')).toHaveCount(0);
  await slider.fill('20');                   // 09:35
  await expect(row('TD2')).toHaveAttribute('data-test', 'true');
  expect(reads.map(a => new Date(a).toISOString())).toEqual(expect.arrayContaining(['2026-10-22T03:45:00.000Z', '2026-10-22T03:50:00.000Z', '2026-10-22T04:05:00.000Z']));
  await expect(page.locator('[data-testid="react-desk"] button', {hasText: /^(Monitor this idea|Approve)$/})).toHaveCount(0);
  await page.getByTestId('desk-test-switch').getByRole('button', {name: 'Live'}).click();
  await expect(banner).toHaveCount(0);
  await expect(row('TD2')).toHaveCount(0);
});
