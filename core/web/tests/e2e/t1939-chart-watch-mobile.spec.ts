import {expect, test} from './support/test';
import {mockBackends} from './support/chart-fixtures';

test.use({hasTouch: true, isMobile: true});

for (const [width, height] of [[384, 723], [698, 616]] as const) test(`T-1939 the manual watch controls keep a readable width at ${width}px`, async ({page}) => {
  test.setTimeout(90_000);
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(new Date('2026-10-26T06:30:00Z'));
  await mockBackends(page);
  await page.goto('/charts');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});

  const tools = page.getByTestId('manual-watch-tools');
  const button = tools.getByRole('button', {name: 'Add this chart'});
  await expect(button).toBeVisible();
  const toolsBox = await tools.boundingBox();
  const buttonBox = await button.boundingBox();
  expect(toolsBox?.width, 'the manual watch rail keeps room for its content').toBeGreaterThanOrEqual(200);
  expect(buttonBox?.height, 'the button text does not wrap vertically').toBeLessThan(100);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  // owner 10 Nov 2026 (too many ?): the manual watch's line left its ? for About this page
  await expect(tools.getByRole('button', {name: 'Help: manual watch'})).toHaveCount(0);
  await page.getByRole('button', {name: 'Help menu'}).click();
  await page.getByRole('menuitem', {name: 'About this page'}).click();
  await expect(page.getByTestId('page-card-guide')).toContainText('Manual watch: Saved on this browser only; watching is never approval.');
});
