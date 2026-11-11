import {test, expect} from './support/test';
import {NOW, VIEW, mockTrades} from './support/trades-fixtures';
import {expectInside, expectNoOverlap, viewport} from './support/layout-relations';

// Owner 8 Nov 2026 (Trades rebuild): the Trades page on its one prepared view (SIMULATED, support/trades-fixtures; every
// backend read answered there or by the safety net, so no live personal P&L is read). At 1280 and on a phone the open
// positions list sits beside (or above) the selected trade's file and the check against Kite: nothing overlaps, every
// figure of an open row is on screen, and no page scrolls sideways.
for (const [w, h] of [[1280, 720], [390, 844]] as const) {
  test(`Trades at ${w}: the open row's figures, its file and the check against Kite fit without overlap`, async ({page}) => {
    await page.clock.setFixedTime(NOW);
    await mockTrades(page);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/personal-trades');
    const row = page.getByTestId('open-row').first();
    await expect(row).toBeVisible({timeout: 30_000});
    for (const word of ['Entry', 'Now', 'Stop', 'Target', 'Held']) await expect(row).toContainText(word);
    await expect(row.getByTestId('open-pnl')).toHaveText(/\+₹405\.00/);
    // owner 10 Nov 2026: the check against Kite is the list's folded footer again (the old page's place)
    const file = page.locator('[data-card="trade"]'), kite = page.getByTestId('list-kite-check');
    await kite.locator('summary').click();
    await expect(file.getByTestId('open-file')).toBeVisible();
    await expect(kite.getByTestId('kite-check')).toHaveAttribute('data-state', 'match');
    await expectNoOverlap(file, kite, 'the trade file does not overlap the check against Kite');
    await expectInside(kite, viewport(page), 'the opened check stays inside the screen', 'x');
    await expectInside(row, viewport(page), 'the open row stays inside the screen', 'x');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'no sideways page scroll').toBe(true);
  });
}

test('Trades: a closed row opens its trade file; a figure's ? there shows its one line', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await mockTrades(page);
  await page.setViewportSize({width: 1280, height: 720});
  await page.goto('/personal-trades');
  const closed = page.getByTestId('closed-row').first();
  await expect(closed).toBeVisible({timeout: 30_000});
  await closed.getByRole('button').first().click();
  const file = page.locator('[data-card="trade"]');
  await expect(file.getByTestId('closed-file')).toBeVisible();
  await expect(file.getByTestId('trade-checks')).toContainText('kept');
  // owner 10 Nov 2026 (too many ?): no ? on a list row; each figure of the file keeps its own (the Net: after charges)
  await expect(page.getByTestId('open-row').first().getByRole('button', {name: 'What this means'})).toHaveCount(0);
  const net = file.getByTestId('trade-facts').locator('div').filter({hasText: 'Net'}).first();
  await net.getByRole('button', {name: 'What this means'}).click();
  await expect(net.getByTestId('help-line')).toHaveText('After charges.');
  // the open row's line, once behind its ?, is in its trade file
  await page.getByTestId('open-row').first().getByRole('button').first().click();
  await expect(file.getByTestId('file-note')).toHaveText(VIEW.parts.open.rows[0].help as string);
});
