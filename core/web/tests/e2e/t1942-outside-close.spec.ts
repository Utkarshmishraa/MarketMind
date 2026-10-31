import {test, expect, type Page} from './support/test';
import {mockShell} from './support/shell-fixtures';

// T-1942 (owner 26 Oct session: "clicking outside an open modal/drawer must close it, Esc too"). FIXTURE page
// /ui-fixture (no backend read), fixed clock, 1366x768, real clicks. One behaviour for every drawer (components/ui/Drawer,
// the app's one drawer stack) and every shell panel (help, tour: the shared useDismiss of components/ui/Popover).
// FUNCTIONAL: a click outside closes, a click inside does not, Esc closes; a click that opens another drawer switches to
// it (it does not just close); a drawer holding text the user typed stays open on an outside click (no typed reason lost).
// Fails on the old code: the drawer and the help / tour panels ignored a click outside (only Esc or Close shut them).
const AT = Date.parse('2026-10-26T11:00:00+05:30');
const OPEN = '.ui-drawer[data-open="true"]';
// the card opener: Money (it has more to show; T-2483: a card title opens a drawer only then, so Events no longer does)

async function open(page: Page) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await page.goto('/ui-fixture');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
}
/** A click on the page beside the drawer, on nothing that opens anything (the page's own padding). */
const clickOutside = (page: Page) => page.locator('#shell-content').click({position: {x: 4, y: 4}});

for (const [width, height] of [[384, 800], [1197, 900], [1366, 768], [1920, 1080]]) {
  test.describe(`T-2088 ${width}x${height}`, () => {
    test.use({viewport: {width, height}, hasTouch: width === 384, isMobile: width === 384});
    test('a retained card opener reopens after its toggle-close click', async ({page}) => {
      await mockShell(page);
      await page.clock.setFixedTime(new Date(AT));
      await page.goto('/ui-fixture');
      const opener = page.locator('[data-card="money"] .ui-card-title');
      await expect(opener).toBeVisible();
      const retained = await opener.elementHandle();
      await opener.click();
      await expect(page.locator(OPEN)).toHaveAttribute('data-drawer', 'card:money');
      // The phone's drawer covers its opener. Dispatch only the deliberate toggle
      // click through the same native DOM event path; reopening uses a real click.
      await opener.dispatchEvent('click');
      await expect(page.locator(OPEN)).toHaveCount(0);
      expect(await opener.evaluate((node, saved) => node === saved, retained)).toBe(true);
      await opener.click();
      await expect(page.locator(OPEN)).toHaveAttribute('data-drawer', 'card:money');
      await page.keyboard.press('Escape');
      await expect(page.locator(OPEN)).toHaveCount(0);
    });
  });
}

test('T-1942 drawers: outside click and Esc close; inside clicks keep it; a click on another opener switches', async ({page}) => {
  await open(page);
  for (const opener of ['[data-kpi="open"]', '[data-card="money"] .ui-card-title']) {
    await page.locator(opener).click();
    const drawer = page.locator(OPEN);
    await expect(drawer).toBeVisible();
    await drawer.locator('.ui-drawer-body').click({position: {x: 8, y: 8}});   // inside: stays
    await drawer.locator('.ui-drawer-title').click();
    await expect(drawer).toBeVisible();
    await clickOutside(page);
    await expect(page.locator(OPEN), `${opener}: an outside click closes it`).toHaveCount(0);
    await page.locator(opener).click();
    await expect(page.locator(OPEN)).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator(OPEN), `${opener}: Esc closes it`).toHaveCount(0);
  }
  // a click on another opener while one is open shows that one; the same opener again toggles it shut
  await page.locator('[data-kpi="open"]').click();
  await expect(page.locator(OPEN)).toHaveAttribute('data-drawer', /.+/);
  const first = await page.locator(OPEN).getAttribute('data-drawer');
  // the other opener sits beside the open drawer (the Money card lies under it at 1366)
  await page.locator('[data-kpi="decide"]').click();
  await expect(page.locator(OPEN)).not.toHaveAttribute('data-drawer', first!);
  await expect(page.locator(OPEN)).toBeVisible();
  await page.locator('[data-kpi="decide"]').click();
  await expect(page.locator(OPEN)).toHaveCount(0);
});

test('T-1942 a drawer holding typed text stays open on an outside click (Esc still closes it)', async ({page}) => {
  await open(page);
  await page.locator('[data-kpi="open"]').click();
  // a reason field in the open drawer (as an approval or restart reason would be)
  await page.locator(`${OPEN} .ui-drawer-body`).evaluate(body => {
    const field = document.createElement('textarea');
    field.setAttribute('aria-label', 'Reason');
    body.prepend(field);
  });
  const reason = page.getByLabel('Reason');
  await reason.fill('approve: level held on volume');
  await clickOutside(page);
  await expect(page.locator(OPEN), 'typed text keeps the drawer open').toBeVisible();
  await expect(reason).toHaveValue('approve: level held on volume');
  await page.keyboard.press('Escape');
  await expect(page.locator(OPEN), 'Esc closes it on purpose').toHaveCount(0);
});

test('T-1942 shell help and tour panels: outside click and Esc close, inside clicks keep them', async ({page}) => {
  await open(page);
  for (const [control, label] of [['help', 'Keyboard shortcuts'], ['tour', 'Tour of the screen']]) {
    await page.locator('[data-control="menu"]').click();
    await page.locator(`[data-control="${control}"]`).click();
    const panel = page.getByRole('dialog', {name: label});
    await expect(panel).toBeVisible();
    await panel.locator('strong').first().click();
    await expect(panel, `${label}: an inside click keeps it`).toBeVisible();
    await clickOutside(page);
    await expect(panel, `${label}: an outside click closes it`).toHaveCount(0);
    await page.locator('[data-control="menu"]').click();
    await page.locator(`[data-control="${control}"]`).click();
    await expect(panel).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(panel, `${label}: Esc closes it`).toHaveCount(0);
    await expect(page.locator('[data-control="menu"]')).toBeFocused();
  }
});
