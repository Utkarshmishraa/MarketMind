import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1923: Desk Review has its three approved views. Watching stays on the Desk in its own drawer.
let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(async () => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

test('Review has Today, Why no alert and Alert history; Watching remains on the Desk', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await page.getByTestId('desk-review-open').click();
  const review = page.getByTestId('desk-review');
  await expect(review.locator('nav button[data-section]')).toHaveText(['Today', 'Why no alert', 'Alert history']);
  await expect(review).not.toContainText('Where things moved');
  await expect(review).not.toContainText('Your day vs MIA');
  await expect(review).not.toContainText('Alert flaws & tuning');
  await expect(review).not.toContainText('Tuning candidates');
  await expect(review.locator('[data-review="today"]')).toBeVisible();
  await expect(review.locator('[data-review="today"]')).toContainText('Results by day');
  await expect(review.locator('[data-review="quiet"]')).toHaveCount(0);
  await review.locator('nav button[data-section="quiet"]').click();
  await expect(review.locator('[data-review="quiet"]')).toBeVisible();
  await page.getByTestId('desk-watching-open').click();
  const watch = page.locator('.ui-drawer[data-open="true"]');
  await expect(watch).toBeVisible();
  await expect(watch).toContainText('Watching');
  await expect(watch.locator('button[data-key="pick:1"]')).toBeVisible();
  await expect(page.getByTestId('desk-watching-open')).toBeVisible();
});
