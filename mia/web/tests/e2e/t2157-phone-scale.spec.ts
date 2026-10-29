import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-2157 (owner 29 Oct 2026: "UI looks bigger on phones"). Root cause: the Comfort density (the default) drew body text at
// 15 px on every width, the type tokens had no phone end, and the T-1951 touch floor grew every chip to 44 px. Now the
// type scale, body text and gaps are fluid between a phone and 1366 (mia/config/ui/tokens.json, one clamp() each) and the
// 44 px floor applies to real controls only. SIMULATED backends, fixed clock. Fails on the old tokens: body 15 px and a
// link chip 44 px tall on a 384 px touch phone.
const facts = (page: Page) => page.evaluate(() => {
  const px = (el: Element | null, prop: string) => (el ? parseFloat(getComputedStyle(el).getPropertyValue(prop)) : NaN);
  const chip = document.querySelector('[data-testid="market-panel"] [data-chip="system"]');
  const controls = [...document.querySelectorAll<HTMLElement>('[data-testid="shell-header"] a[href], [data-testid="shell-header"] button, [data-testid="market-panel"] button')]
    .filter(el => el.checkVisibility() && !el.matches('.ui-chip, [data-chip]'))
    .map(el => ({name: el.getAttribute('aria-label') || el.textContent?.trim() || el.tagName, h: el.getBoundingClientRect().height, w: el.getBoundingClientRect().width}));
  return {body: px(document.body, 'font-size'), link: px(document.querySelector('[data-testid="shell-header"] nav a'), 'font-size'),
    chipH: chip ? chip.getBoundingClientRect().height : NaN, controls};
});

test('T-2157 a 384 px touch phone: smaller body text and type, chips stay small, every real control is still 44 px', async ({browser}) => {
  const context = await browser.newContext({baseURL: BASE_URL, viewport: {width: 384, height: 800}, isMobile: true, hasTouch: true, reducedMotion: 'reduce'});
  const page = await context.newPage();
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.goto('/backtesting');
  await expect(page.getByTestId('market-panel').locator('tr[data-index="NIFTY 50"] td').first()).toHaveText('22,687.65', {timeout: 30_000});
  const f = await facts(page);
  expect(f.body, 'body text on a phone').toBeGreaterThanOrEqual(13);
  expect(f.body, 'body text on a phone').toBeLessThanOrEqual(14);
  expect(f.link, 'the 14 px type token on a phone').toBeLessThanOrEqual(13.1);
  expect(f.chipH, 'a link chip is not grown to 44 px').toBeLessThanOrEqual(30);
  expect(f.chipH, 'a link chip keeps a 24 px target').toBeGreaterThanOrEqual(24);
  expect(f.controls.length, 'header controls found').toBeGreaterThan(5);
  const small = f.controls.filter(c => Math.min(c.h, c.w) < LAYOUT.touchTarget - 0.5).map(c => `${c.name} ${Math.round(c.w)}x${Math.round(c.h)}`);
  expect(small, 'every real control is a 44 px target on touch').toEqual([]);
  // a KPI value is smaller on the phone than on the desktop (the 20 px token's phone end)
  await page.goto('/dashboard');
  const kpi = page.locator('.ui-kpi-value').first();
  await expect(kpi).toBeVisible({timeout: 30_000});
  expect(await kpi.evaluate(el => parseFloat(getComputedStyle(el).fontSize))).toBeLessThanOrEqual(16);
  await context.close();
});

test('T-2157 1366x768 with a mouse: the desktop sizes are unchanged', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.setViewportSize({width: LAYOUT.viewports.laptop.w, height: LAYOUT.viewports.laptop.h});
  await page.goto('/backtesting');
  await expect(page.getByTestId('market-panel').locator('tr[data-index="NIFTY 50"] td').first()).toHaveText('22,687.65', {timeout: 30_000});
  const f = await facts(page);
  expect(f.body, 'Comfort body text at the design target').toBe(15);
  expect(f.link, 'the 14 px type token at the design target').toBe(14);
  expect(f.chipH, 'a chip keeps its own height with a mouse').toBeLessThanOrEqual(24);
  await page.goto('/dashboard');
  const kpi = page.locator('.ui-kpi-value').first();
  await expect(kpi).toBeVisible({timeout: 30_000});
  expect(await kpi.evaluate(el => parseFloat(getComputedStyle(el).fontSize))).toBe(20);
});
