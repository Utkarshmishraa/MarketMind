import {test, expect, type Locator, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {ALL_CARDS_VIEWPORT, AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {NOW, mockTrades} from './support/trades-fixtures';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';

// Live finding on production f314c097 (23 Oct 2026): popovers did not close with Esc or a click outside (Dashboard
// "Events today (i)", Trades "Why am I seeing this?"), and the Events note was hidden under the Sectors card (it opened
// inside the Levels card's own scroll box). Now every popover is the shared components/ui/Popover: Esc closes it and puts
// focus back on its button, a click outside closes it, and it floats above the cards inside the viewport.
// SIMULATED backends (support fixtures), fixed clock. FUNCTIONAL: each opens with its words and closes both ways.
// UX: the open note is the topmost thing at its own centre (nothing covers it) and fully on screen.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

/** The open note is on screen and nothing (a card) is painted over it. */
async function expectOnTop(page: Page, note: Locator) {
  await expect(note).toBeVisible();
  const r = await note.evaluate(el => {
    const b = el.getBoundingClientRect();
    const points = [[b.left + b.width / 2, b.top + b.height / 2], [b.left + 6, b.top + 6], [b.right - 6, b.bottom - 6]];
    return {inside: b.left >= 0 && b.top >= 0 && b.right <= innerWidth && b.bottom <= innerHeight,
      covered: points.filter(([x, y]) => { const hit = document.elementFromPoint(x, y); return !hit || !el.contains(hit); }).length};
  });
  expect(r.inside, 'the note is fully inside the viewport').toBe(true);
  expect(r.covered, 'no card is painted over the note').toBe(0);
}

async function expectClosesBothWays(page: Page, button: Locator, note: () => Locator, outside: Locator) {
  await button.click();
  await expectOnTop(page, note());
  await expect(button).toHaveAttribute('aria-expanded', 'true');
  await page.keyboard.press('Escape');
  await expect(note()).toHaveCount(0);
  await expect(button).toHaveAttribute('aria-expanded', 'false');
  await expect(button).toBeFocused();
  await button.click();
  await expect(note()).toBeVisible();
  await outside.click({position: {x: 4, y: 4}});
  await expect(note()).toHaveCount(0);
}

test('Dashboard "Events today (i)": Esc and a click outside close it, focus returns, it floats above the Sectors card', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  // T-1765: with the heatmap centred, Levels to watch is listed under More at 1366; it is tested where it is drawn
  await page.setViewportSize(ALL_CARDS_VIEWPORT);
  await page.goto('/dashboard');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  const levels = page.locator('[data-card="plan"]');
  const button = levels.getByRole('button', {name: 'Events details'});
  await expectClosesBothWays(page, button, () => page.locator('#pre-info-events-today'), page.getByTestId('shell-brand'));
});

test('Trades "Why am I seeing this?": Esc and a click outside close it, focus returns, nothing covers it', async ({page}) => {
  await mockTrades(page);
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  const head = page.getByTestId('trade-head');
  const button = head.getByRole('button', {name: 'Why am I seeing this?'});
  await expectClosesBothWays(page, button, () => page.locator('[data-popover-panel][role="note"]'), page.getByTestId('shell-brand'));
});

test('Options ⓘ and the page "?" use the same popover: Esc closes and returns focus, a click outside closes', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  const info = page.locator('[data-info] > button').first();
  await expectClosesBothWays(page, info, () => page.locator('[data-info] [data-popover-panel]:not([hidden])'), page.getByTestId('shell-brand'));
  // the shell's own "?" menu keeps the same behaviour (shared useDismiss)
  const menu = page.getByRole('button', {name: 'Help menu'});
  await menu.click();
  await expect(page.locator('#shell-help-menu')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('#shell-help-menu')).toHaveCount(0);
  await expect(menu).toBeFocused();
});
