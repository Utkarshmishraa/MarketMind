import { expect, test } from '@playwright/test';

test('home session text is rendered after hydration without React mismatch errors', async ({ page }) => {
  const reactErrors = [];
  page.on('console', (message) => {
    if (message.type() === 'error' && /hydration|#418|#425/i.test(message.text())) {
      reactErrors.push(`${message.text()} (${JSON.stringify(message.location())})`);
    }
  });
  page.on('pageerror', (error) => {
    if (/hydration|#418|#425/i.test(error.message)) reactErrors.push(error.message);
  });
  await page.addInitScript(() => {
    const NativeDate = Date;
    const fixedNow = NativeDate.parse('2026-10-10T04:00:00.000Z');
    window.Date = class extends NativeDate {
      constructor(...args) { super(...(args.length ? args : [fixedNow])); }
      static now() { return fixedNow; }
    };
  });

  await page.goto('/', { waitUntil: 'domcontentloaded' });
  await expect(page.getByText('Weekend', { exact: true })).toBeVisible();
  expect(reactErrors, reactErrors.join('\n')).toEqual([]);
});
