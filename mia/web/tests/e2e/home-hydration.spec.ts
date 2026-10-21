import { expect, test } from './support/test';

test('root redirects to the canonical Dashboard without hydration mismatch errors', async ({ page }) => {
  const reactErrors = [];
  page.on('console', (message) => {
    if (message.type() === 'error' && /hydration|#418|#425/i.test(message.text())) {
      reactErrors.push(`${message.text()} (${JSON.stringify(message.location())})`);
    }
  });
  page.on('pageerror', (error) => {
    if (/hydration|#418|#425/i.test(error.message)) reactErrors.push(error.message);
  });
  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page).toHaveURL(/\/dashboard(?:\?|$)/);
  await expect(page.getByRole('navigation', {name: 'Page tabs'}).getByRole('link', {name: 'Dashboard', exact: true})).toBeVisible();
  expect(reactErrors, reactErrors.join('\n')).toEqual([]);
});
