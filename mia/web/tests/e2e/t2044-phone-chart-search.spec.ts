import {expect, test} from './support/test';
import {mockBackends} from './support/chart-fixtures';

test.use({hasTouch: true, isMobile: true});

test('T-2044 phone chart search keeps Go in the viewport and tappable', async ({page}) => {
  const width = 384;
  await page.setViewportSize({width, height: 723});
  await page.clock.setFixedTime(new Date('2026-10-26T06:30:00Z'));
  await mockBackends(page);
  await page.goto('/chart');

  const search = page.getByRole('search');
  const input = search.getByRole('searchbox');
  const go = search.getByRole('button', {name: 'Go'});
  await expect(input).toBeVisible();
  await expect(go).toBeVisible();
  const box = await go.boundingBox();
  expect(box?.x).toBeGreaterThanOrEqual(0);
  expect(box?.x! + box?.width!).toBeLessThanOrEqual(width);
  expect(box?.height).toBeGreaterThanOrEqual(44);
  const dimensions = await search.evaluate(el => ({scroll: el.scrollWidth, client: el.clientWidth}));
  expect(dimensions.scroll).toBeLessThanOrEqual(dimensions.client);
});
