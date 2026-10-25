import {test, expect, type Page} from './support/test';
import {AT, mockBackends} from './support/chart-fixtures';

// T-1486 (design review #15, dataviz review 23 Oct): chart colours come from the UI tokens (mia/config/ui/tokens.json)
// for the theme in use. SIMULATED data, every backend mocked, fixed clock. Fails on the old code: the PDH level was the
// same amber #f59e0b and EMA 9 the same pink #f472b6 in both themes (EMA 9 2.58:1, VWAP 1.87:1 on the light plot).

const TOKENS = {   // mia/config/ui/tokens.json: lineStrong (market levels) and muted (EMA 9)
  dark: {lineStrong: 'rgb(110, 120, 135)', muted: 'rgb(169, 178, 191)'},
  light: {lineStrong: 'rgb(125, 135, 149)', muted: 'rgb(74, 84, 98)'},
};

async function openNifty(page: Page, theme: 'dark' | 'light') {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  // dark is the default (no attribute); light is the switch both apps use (as t1100-light-theme), set before the symbol
  // is opened so its lines and swatches are built in that theme
  if (theme === 'light') await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
  await page.locator('nav[aria-label="Symbols"]').getByText('NIFTY 50', {exact: true}).click();
  await expect(page.getByRole('button', {name: /^Focus chart on PDH /})).toBeVisible({timeout: 20_000});
}
const swatch = (page: Page, name: RegExp) => page.getByRole('button', {name}).locator('i').first()
  .evaluate(el => getComputedStyle(el).borderTopColor);

for (const theme of ['dark', 'light'] as const) {
  test(`T-1486 ${theme}: market levels and indicators are drawn in the ${theme} token tones`, async ({page}) => {
    await openNifty(page, theme);
    expect(await page.evaluate(() => document.documentElement.dataset.theme || 'dark')).toBe(theme);
    expect(await swatch(page, /^Focus chart on PDH /), 'PDH: the one market-level grey').toBe(TOKENS[theme].lineStrong);
    expect(await swatch(page, /^Focus chart on PDL /), 'PDL: the same grey, told apart by its name').toBe(TOKENS[theme].lineStrong);
    const more = page.getByTestId('live-chart-more-menu');
    await more.getByRole('button', {name: 'More chart settings'}).click();
    const ema9 = more.locator('button[data-ind="ema9"] i');
    await expect(ema9).toBeVisible();
    expect(await ema9.evaluate(el => getComputedStyle(el).borderTopColor), 'EMA 9: muted').toBe(TOKENS[theme].muted);
  });
}
