import {test, expect} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-1576 (lead decision 24 Oct, last web gate failure: t595 Holdings at 1673 had a 13.6 % empty band). The page's
// explanation was a floating "?" over the bottom-right of every page, and every template page reserved 56 px of empty
// padding under its cards for it. It then sat in the alerts rail's foot; since T-2116 closes that rail on every load, it
// was out of reach until the rail was opened (29 Oct). It is now "About this page" in the header's ? menu on every page:
// what it means, where it comes from; reachable with the keyboard, Esc closes it and puts focus back on the ? button.
// SIMULATED backends (support/shell-fixtures), fixed clock. Fails on the old shell: no such menu item (the button was in
// the closed rail's foot).
for (const path of ['/trades?tab=holdings', '/home', '/research']) {
  test(`T-1576 ${path}: "About this page" is in the header ? menu with the rail closed, no reserve under the page`, async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.setViewportSize({width: 1366, height: 768});
    await page.goto(path);
    await expect(page.getByTestId('shell-rail')).toHaveAttribute('data-open', 'false');   // the rail stays closed
    await expect(page.locator('.page-learning-help')).toHaveCount(0);
    await expect(page.getByTestId('alert-box').getByRole('button', {name: 'About this page'})).toHaveCount(0);   // not in the rail foot
    const pad = await page.evaluate(() => {
      const main = document.querySelector('.content-wrap > main') as HTMLElement | null;
      return main ? parseFloat(getComputedStyle(main).paddingBottom) : 0;
    });
    expect(pad, 'no bottom band is reserved under the page').toBeLessThan(56);

    const menuButton = page.getByTestId('shell-header').locator('[data-control="menu"]');
    await menuButton.click();
    const about = page.getByRole('menu', {name: 'Help and display'}).getByRole('menuitem', {name: 'About this page'});
    await expect(about).toBeVisible({timeout: 30_000});
    await about.press('Enter');   // keyboard: the menu item opens the explanation
    const dialog = page.getByRole('dialog', {name: 'About this page'});
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText('What it means for you');
    await expect(dialog).toContainText('Where it comes from');
    await expect(dialog).toBeInViewport({ratio: 1});
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
    await expect(menuButton).toBeFocused();
    await expect(page.getByTestId('shell-rail')).toHaveAttribute('data-open', 'false');
  });
}
