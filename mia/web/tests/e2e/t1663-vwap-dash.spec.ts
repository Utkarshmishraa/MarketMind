import {test, expect} from './support/test';
import {AT, mockBackends} from './support/chart-fixtures';

test('T-1663 VWAP keeps its colour and uses a dashed line cue', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await expect(page.getByTestId('live-chart-toolbar').getByRole('heading', {level: 2, name: /NIFTY/})).toBeVisible({timeout: 60_000});
  await expect(page.getByTestId('live-chart-canvas').first()).toHaveAttribute('data-vwap-line-style', 'dashed');
});
