import {test, expect} from './support/test';
import {SHELL_NOW, mockShell, openAlerts} from './support/shell-fixtures';

// T-1576 (lead decision 24 Oct, last web gate failure: t595 Holdings at 1673 had a 13.6 % empty band). The page's
// explanation was a floating "?" over the bottom-right of every page, and every template page reserved 56 px of empty
// padding under its cards for it. It is now "About this page" in the right rail's foot, beside "Checked HH:MM": same
// popover (what it means, where it comes from), reachable with the keyboard, Esc closes it and puts focus back.
// SIMULATED backends (support/shell-fixtures), fixed clock. Fails on the old shell: no such button, the floating
// .page-learning-help is drawn and the page's <main> has 56 px of bottom padding.
for (const path of ['/portfolio', '/dashboard', '/backtesting']) {
  test(`T-1576 ${path}: "About this page" sits in the rail foot beside Checked, no reserve under the page`, async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.setViewportSize({width: 1366, height: 768});
    await page.goto(path);
    await openAlerts(page);   // T-2116: the alerts rail is closed on load; the header's alert icon opens it
    const box = page.getByTestId('alert-box');
    const help = box.getByRole('button', {name: 'About this page'});
    await expect(help).toBeVisible({timeout: 30_000});
    await expect(page.locator('.page-learning-help')).toHaveCount(0);
    const f = await page.evaluate(() => {
      const checked = document.querySelector('[data-testid="alert-checked"]')!.getBoundingClientRect();
      const button = document.querySelector('[data-testid="alert-box"] [aria-label="About this page"]')!.getBoundingClientRect();
      const main = document.querySelector('.content-wrap > main') as HTMLElement | null;
      return {sameRow: Math.abs((checked.top + checked.bottom) / 2 - (button.top + button.bottom) / 2), right: button.left >= checked.right,
        onScreen: button.bottom <= innerHeight, pad: main ? parseFloat(getComputedStyle(main).paddingBottom) : 0};
    });
    expect(f.sameRow, 'the button is on the Checked line').toBeLessThanOrEqual(4);
    expect(f.right, 'the button is right of Checked').toBe(true);
    expect(f.onScreen, 'the button is on screen').toBe(true);
    expect(f.pad, 'no bottom band is reserved under the page').toBeLessThan(56);

    // keyboard: focus, Enter opens the explanation, Esc closes it and focus returns to the button
    await help.focus();
    await page.keyboard.press('Enter');
    const note = page.getByRole('note').filter({hasText: 'What it means for you'});
    await expect(note).toBeVisible();
    await expect(note).toContainText('Where it comes from');
    await page.keyboard.press('Escape');
    await expect(note).toHaveCount(0);
    await expect(help).toBeFocused();
  });
}
