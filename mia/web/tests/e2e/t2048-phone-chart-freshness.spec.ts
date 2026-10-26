import {expect, test} from './support/test';
import {mockBackends} from './support/chart-fixtures';

test.use({hasTouch: true, isMobile: true});

test('T-2048 phone chart status wraps instead of hiding its as-of time and age', async ({page}) => {
  await page.setViewportSize({width: 384, height: 723});
  await page.clock.setFixedTime(new Date('2026-10-26T12:00:00Z'));
  await mockBackends(page);
  await page.goto('/chart');

  const status = page.getByTestId('live-chart-last-price');
  await expect(status).toBeVisible();
  await expect(status).toContainText('market closed');
  await expect(status).toContainText('as of');
  const size = await status.evaluate(el => ({
    scrollWidth: el.scrollWidth,
    clientWidth: el.clientWidth,
    scrollHeight: el.scrollHeight,
    clientHeight: el.clientHeight,
    textOverflow: getComputedStyle(el).textOverflow,
    rect: el.getBoundingClientRect().toJSON(),
  }));
  expect(size.scrollWidth).toBeLessThanOrEqual(size.clientWidth);
  expect(size.scrollHeight).toBeLessThanOrEqual(size.clientHeight);
  expect(size.textOverflow).not.toBe('ellipsis');
  expect(size.rect.x).toBeGreaterThanOrEqual(0);
  expect(size.rect.right).toBeLessThanOrEqual(384);
});
