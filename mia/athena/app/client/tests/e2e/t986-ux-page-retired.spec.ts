import {test, expect} from './support/test';

test('the retired UX review page is absent from navigation and routes', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-18T10:00:00+05:30'));
  await page.route('**/api/**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: '{}',
  }));

  await page.goto('/dashboard', {waitUntil: 'domcontentloaded'});
  const primary = page.getByRole('navigation', {name: 'Primary'});
  const more = primary.getByRole('button', {name: /More pages/});
  if (await more.count()) await more.click();
  await expect(primary.getByRole('link', {name: 'UX designs', exact: true})).toHaveCount(0);

  const response = await page.goto('/ux-designs', {waitUntil: 'domcontentloaded'});
  expect(response?.status(), 'the retired page has no route').toBe(404);
});
