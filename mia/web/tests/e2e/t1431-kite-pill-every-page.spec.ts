import {test, expect} from './support/test';
import {SHELL_NOW, indicesBody, mockShell} from './support/shell-fixtures';

// SIMULATED, fixed clock. The shell context supplies the threshold; Options and Charts do not supply it.
// Cover both cold loads and client navigation, so a page cannot change the meaning of the shared Kite state.
for (const ageSeconds of [22, 121]) {
  test(`T-1431 Kite quotes ${ageSeconds} s old have the same state on Dashboard, Options and Charts`, async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await page.setViewportSize({width: 1366, height: 768});
    await mockShell(page, {context: {staleSeconds: 120}, indices: indicesBody({ageMs: ageSeconds * 1000})});
    const expected = ageSeconds > 120 ? 'Kite STALE' : 'Kite OK';
    const chip = page.getByTestId('market-panel').locator('[data-chip="kite"]');
    for (const [path, label] of [['/dashboard', 'Dashboard'], ['/market-insight', 'Options'], ['/chart', 'Charts']]) {
      await page.goto(path);
      await expect(chip, `${label}: cold load`).toHaveText(expected);
      await expect(chip).not.toHaveAttribute('title', /limit unavailable/);
      await expect(chip).toHaveAttribute('title', new RegExp(`quotes ${ageSeconds > 60 ? '2 min' : '22 s'}`));
    }
    for (const label of ['Options', 'Dashboard', 'Charts']) {
      await page.getByTestId('shell-header').getByRole('link', {name: label, exact: true}).click();
      await expect(chip, `${label}: client navigation`).toHaveText(expected);
      await expect(chip).not.toHaveAttribute('title', /limit unavailable/);
    }
  });
}

test('T-1431 an unreadable threshold stays explicitly unverified instead of assuming freshness', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page, {context: {staleSeconds: null}, indices: indicesBody({ageMs: 22000})});
  await page.goto('/market-insight');
  const chip = page.getByTestId('market-panel').locator('[data-chip="kite"]');
  await expect(chip).toHaveText('Kite STALE');
  await expect(chip).toHaveAttribute('title', /stale limit unavailable/);
});
