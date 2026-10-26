import {test, expect, type Page} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-1917 (owner 25 Oct): a tester (a Tailscale login not in MIA_OWNER_TAILSCALE_LOGINS; the server says so in
// /api/shell/machine access) sees only Dashboard, Desk, Trades, Options, Charts, Backtest and AI in the header, and no
// Holdings tab; the owner keeps all eight pages. SIMULATED backends, fixed clock. The server-side refusal of the other
// pages and of every write is tests/t1917-tester-access.test.js (middleware).
const TESTER = ['Dashboard', 'Desk', 'Trades', 'Options', 'Charts', 'Backtest', 'AI'];
const navLabels = (page: Page) => page.locator('[data-testid="shell-header"] nav[aria-label="Pages"] a');
const tabLabels = (page: Page) => page.locator('[data-testid="shell-header"] [data-testid="page-tabs"] a');

test('T-1917 a tester sees seven pages and no Holdings tab', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page, {machine: {access: 'tester', readOnly: true}});
  await page.goto('/personal-trades');
  await expect(navLabels(page)).toHaveText(TESTER, {timeout: 30_000});
  await expect(navLabels(page).filter({hasText: 'AI'})).toHaveAttribute('href', '/system?tab=ai');
  await expect(tabLabels(page)).toHaveText(['Today', 'History']);
});

test('T-1917 the owner keeps every page and the Holdings tab', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.goto('/personal-trades');
  await expect(navLabels(page)).toHaveText(['Dashboard', 'Desk', 'Trades', 'Options', 'Charts', 'News', 'Backtest', 'System'], {timeout: 30_000});
  await expect(tabLabels(page)).toHaveText(['Today', 'History', 'Holdings']);
});

// T-1953: the machine answer is held back; before it arrives the menu shows only the tester pages (no owner-only flash),
// then a tester keeps seven pages and an owner gets all eight.
for (const access of ['tester', 'owner'] as const) {
  test(`T-1953 no owner-only page before the role arrives (${access})`, async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    let release!: () => void;
    const held = new Promise<void>((resolve) => { release = resolve; });
    await page.route('**/api/shell/machine', async (route) => {
      await held;
      await route.fulfill({status: 200, contentType: 'application/json',
        body: JSON.stringify({role: 'live', source: 'e2e fixture', access, readOnly: access !== 'owner'})});
    });
    await page.goto('/personal-trades');
    await expect(navLabels(page)).toHaveText(TESTER, {timeout: 30_000});
    await expect(page.locator('[data-testid="shell-header"] a[href="/news"], [data-testid="shell-header"] a[href="/system"]')).toHaveCount(0);
    release();
    await expect(navLabels(page)).toHaveText(access === 'tester' ? TESTER
      : ['Dashboard', 'Desk', 'Trades', 'Options', 'Charts', 'News', 'Backtest', 'System']);
  });
}
