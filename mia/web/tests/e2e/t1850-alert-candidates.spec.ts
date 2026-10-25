import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1850 (alert review phase 3): Desk › Review › Tuning candidates shows each OPEN alert candidate of the nightly search
// as a card (the flaw, the one parameter it changes, development and holdout against the current rules, REPLAY /
// SIMULATED). Approve stays disabled with the server's reason (no forward paper track yet); Reject needs a written
// reason and is recorded through the app's write proxy. Fails on the old Desk: the candidates were not shown at all.
// SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

test('a candidate card: its numbers, Approve disabled with the reason, Reject only with a reason, then recorded', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await page.getByTestId('desk-review-open').click();
  const review = page.getByTestId('desk-review');
  await review.locator('nav button[data-section="candidates"]').click();
  const card = review.getByTestId('alert-candidate');
  await expect(card).toHaveCount(1);
  await expect(card.locator('h4')).toHaveText('Wick entry: close beyond range bars → 2');   // plain words; the raw name is the tooltip
  await expect(card.locator('h4')).toHaveAttribute('title', 'Wick entry: activation_filters.close_beyond_range_bars → 2');
  await expect(card).toContainText('64 trades · expectancy +₹22 vs −₹90 now (per trade, after costs)');
  await expect(card).toContainText('240 trades · expectancy +₹35 vs −₹120 now');
  await expect(card.getByTestId('candidate-approve')).toBeDisabled();
  await expect(card.getByTestId('candidate-why-not')).toHaveText('Approve: not ready: no forward paper track on live sessions yet (phase 3)');
  await expect(card.getByTestId('candidate-why-not')).toHaveAttribute('title', 'FORWARD_TRACK_MISSING: no forward paper track on live sessions yet (phase 3)');
  await expect(card.getByTestId('candidate-reject')).toBeDisabled();
  await card.getByLabel('Why').fill('SIMULATED: fewer entries is not what I want');
  await card.getByTestId('candidate-reject').click();
  await expect(card.locator('[role="status"]')).toHaveText('Recorded: rejected. Nothing live changed.');
  expect(fx.posts.filter(p => p.path === '/api/orchestrator/alert-review/decisions')).toEqual([{path: '/api/orchestrator/alert-review/decisions',
    evaluation_id: 'WICK_ACTIVATION:activation_filters.close_beyond_range_bars=2@2026-10-25T02:00:00+00:00', decision: 'REJECT', reason: 'SIMULATED: fewer entries is not what I want'}]);
});

test('T-1923 alert flaws and tuning candidates also live in Backtest research', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await page.goto('/backtesting?tab=alert-review');
  await expect(page.getByTestId('backtest-alert-review')).toBeVisible();
  await expect(page.getByRole('heading', {name: 'Alert flaws & tuning'})).toBeVisible();
  await expect(page.getByRole('heading', {name: 'Tuning candidates'})).toBeVisible();
  await expect(page.getByTestId('alert-candidate')).toHaveCount(1);
  await expect(page.getByTestId('alert-candidate').getByTestId('candidate-approve')).toBeDisabled();
});
