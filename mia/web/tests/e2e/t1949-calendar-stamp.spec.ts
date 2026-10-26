import {expect, test} from './support/test';
import {BRIEF_AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

test('T-1949 calendar source time is rendered as readable IST, not a raw ISO stamp', async ({page}) => {
  await page.setViewportSize({width: 384, height: 723});
  await page.clock.setFixedTime(new Date(BRIEF_AT));
  await mockBackends(page, MONITOR, PREMARKET_PLAN);
  await page.goto('/dashboard');

  const calendar = page.getByRole('heading', {name: 'Today’s calendar'}).locator('xpath=..');
  await expect(calendar).toBeVisible();
  const source = calendar.locator('small').first();
  await expect(source).toContainText('IST');
  await expect(source).not.toContainText(/\d{4}-\d{2}-\d{2}T/);

  await calendar.getByRole('button', {name: 'Calendar details'}).click();
  const details = page.getByRole('note');
  await expect(details).toContainText('IST');
  await expect(details).not.toContainText(/\d{4}-\d{2}-\d{2}T/);
});
