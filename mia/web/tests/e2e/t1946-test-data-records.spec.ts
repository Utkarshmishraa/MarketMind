// T-1946 / T-2080 (live 29 Oct 03:20: TEST data pressed, every lane 0, "choose a recorded session on Backtest · Test a
// day"). Behaviour: TEST data opens the newest finished Test-a-day run by itself; with none (the 26 Oct runs FAILED
// MemoryError) the lane says why, in words, and how to start one. SIMULATED fixture (tests/e2e/desk-fixture.cjs).
import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));

const FAILED = {label: 'TEST / HISTORICAL REPLAY (SIMULATED)', test: true, configured: true, days: ['2026-10-26'],
  runs: [{run_id: '2026-10-26_20261028T022401Z', session: '2026-10-26', state: 'FAILED', error: 'MemoryError',
    started_at: '2026-10-28T02:24:13+00:00', finished_at: '2026-10-28T02:24:43+00:00'}]};

for (const size of [{width: 1366, height: 768}, {width: 384, height: 800}]) {
  test(`T-1946 TEST data with no finished run says why and how to start one at ${size.width}x${size.height}`, async ({page}) => {
    await page.setViewportSize(size);
    await openNew(page, fx, {override: u => (u.pathname.endsWith('/test-day/runs') ? FAILED : undefined)});
    await readyNew(page);
    await page.getByTestId('desk-test-switch').getByRole('button', {name: 'TEST data'}).click();
    const desk = page.getByTestId('react-desk');
    await expect(desk).toHaveAttribute('data-test', 'true');
    const why = page.getByTestId('desk-test-norun');
    await expect(why).toBeVisible();
    await expect(why).toContainText('No finished Test-a-day run yet. The last run (Mon 26 Oct) stopped: ran out of its memory allowance.');
    await expect(why).toContainText('To start one: Backtest › Test a day, pick a recorded day and press Run this day');
    await expect(desk).not.toContainText('MemoryError');
  });
}

test('T-1946 TEST data opens the newest finished run by itself (old: 0 rows until one was picked on Backtest)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await openNew(page, fx);
  await readyNew(page);
  await page.getByTestId('desk-test-switch').getByRole('button', {name: 'TEST data'}).click();
  await expect(page.getByTestId('desk-test-banner')).toContainText('TEST DATA · Test a day of 2026-10-22 at 09:15 IST (SIMULATED)');
  await expect(page.getByTestId('desk-test-time')).toBeVisible();   // the TEST time slider of the run
  await expect(page.getByTestId('desk-test-norun')).toHaveCount(0);
});
