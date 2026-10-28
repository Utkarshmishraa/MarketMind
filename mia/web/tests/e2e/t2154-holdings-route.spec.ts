// T-2154 (live check 29 Oct 03:20, docs/reviews/2026-10-29-owner-requests-live-check.md item 21): /holdings was a 404
// page. Behaviour: /holdings lands on the Holdings page (/portfolio), never the not-found page. Mocked shell, fixed clock.
import {test, expect} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

for (const size of [{width: 1366, height: 768}, {width: 384, height: 800}]) {
  test(`T-2154 /holdings opens the Holdings page at ${size.width}x${size.height}`, async ({page}) => {
    await page.setViewportSize(size);
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    const answer = await page.goto('/holdings');
    expect(answer?.status()).not.toBe(404);
    await expect(page).toHaveURL(/\/portfolio$/);
    await expect(page.locator('body')).not.toContainText(/404|could not be found/i);
  });
}
