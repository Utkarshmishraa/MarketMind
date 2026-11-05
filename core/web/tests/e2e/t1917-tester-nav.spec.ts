import {test, expect, type Page} from './support/test';
import {ALERTS_VIEW, SHELL_NOW, mockShell} from './support/shell-fixtures';
import {stripPrivate} from '../../lib/owner-private.mjs';
import {mockTrades} from './support/trades-fixtures';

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

// T-1953: the machine answer is held back; before it arrives no owner-only page or tab is a link or visible (no flash).
// Gate 26 Oct: their space is held, so when the owner's answer arrives they appear in place and nothing in the header
// moves; a tester's answer leaves the seven pages.
const OWNER = ['Dashboard', 'Desk', 'Trades', 'Options', 'Charts', 'News', 'Backtest', 'System'];
const headerBoxes = (page: Page) => page.locator('[data-testid="shell-header"] a').evaluateAll((links) =>
  Object.fromEntries(links.map((a) => { const r = a.getBoundingClientRect(); return [a.getAttribute('href'), [Math.round(r.x), Math.round(r.y), Math.round(r.width)]]; })));
for (const access of ['tester', 'owner'] as const) {
  test(`T-1953 no owner-only page before the role arrives (${access})`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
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
    await expect(navLabels(page)).toHaveText(['Dashboard', 'Desk', 'Trades', 'Options', 'Charts', 'Backtest'], {timeout: 30_000});
    await expect(tabLabels(page)).toHaveText(['Today', 'History']);
    // the page menu and page tabs (owner 4 Nov: the header's status chips hold the Ready chip, a link to System › Health
    // for every viewer, which is not a page of the menu)
    const pagesAndTabs = ['/news', '/system', '/portfolio'].map(href => `[data-testid="shell-header"] :is(nav, [data-testid="page-tabs"]) a[href="${href}"]`).join(', ');
    await expect(page.locator(pagesAndTabs)).toHaveCount(0);
    await expect(page.getByTestId('shell-header').getByText('News', {exact: true})).toBeHidden();
    await expect(page.getByTestId('shell-header').getByText('Holdings', {exact: true})).toBeHidden();
    const before = await headerBoxes(page);
    release();
    if (access === 'tester') {
      await expect(navLabels(page)).toHaveText(TESTER);
      await expect(tabLabels(page)).toHaveText(['Today', 'History']);
      return;
    }
    await expect(navLabels(page)).toHaveText(OWNER);
    await expect(tabLabels(page)).toHaveText(['Today', 'History', 'Holdings']);
    const after = await headerBoxes(page);
    for (const [href, box] of Object.entries(before)) expect(after[href as string], `${href} moved`).toEqual(box);
  });
}

// T-1981 (owner 26 Oct): testers never see the owner's trades or P&L. The server refuses the personal reads (403 with the
// plain reason) and serves the desk monitor stripped (lib/owner-private.mjs: no active / closed_today, private_to_owner);
// these fixtures are those answers. A tester's Dashboard and Trades show one plain line and no owner money or trade row;
// the owner's are unchanged. Phone size, coarse pointer, SIMULATED data, fixed clock.
test.describe('T-1981 owner trades are private', () => {
  test.use({viewport: {width: 384, height: 800}, hasTouch: true, isMobile: true});
  const PRIVATE = 'Your trades are private to the account owner.';
  const refused = {status: 403, contentType: 'application/json', body: JSON.stringify({detail: PRIVATE, private: true})};
  const asTester = (page: Page) => page.route('**/api/shell/machine', (route) => route.fulfill({status: 200, contentType: 'application/json',
    body: JSON.stringify({role: 'live', source: 'e2e fixture', access: 'tester', readOnly: true})}));
  const refusePersonal = async (page: Page) => {
    for (const glob of ['**/api/trades/personal/**', '**/api/trades/analytics*', '**/api/ideas/risk-day*', '**/api/ideas/risk-budget*']) {
      await page.route(glob, (route) => route.fulfill(refused));
    }
  };

  test('a tester Trades page shows one plain line and no owner trade row', async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    // the shell's alerts read is a stripped read too (middleware -> /api/private-read): the server's own stripPrivate.
    // T-1999: it is read when the page starts, so the old unstripped fixture showed the owner's alerts before this check
    await mockTrades(page, {alerts: stripPrivate(ALERTS_VIEW)});
    await refusePersonal(page);
    await asTester(page);
    await page.goto('/personal-trades');
    await expect(page.getByTestId('owner-trades-private')).toHaveText(PRIVATE, {timeout: 30_000});
    await expect(page.getByTestId('pt-page')).toHaveCount(0);
    await expect(page.getByTestId('personal-trades-private')).not.toContainText(/KALYANKJIL|AXISBANK|₹/);
    await expect(page.locator('body')).not.toContainText(/KALYANKJIL|AXISBANK/);
  });

  test('the owner Trades page keeps the trade rows', async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await mockTrades(page);
    await page.goto('/personal-trades');
    await expect(page.getByTestId('pt-page')).toBeVisible({timeout: 30_000});
    await expect(page.getByTestId('pt-page')).toContainText('KALYANKJIL');
    await expect(page.getByTestId('owner-trades-private')).toHaveCount(0);
  });
});
