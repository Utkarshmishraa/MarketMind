import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {AT as DASH_AT, MONITOR, mockBackends as mockDashboard} from './support/dashboard-fixtures';
import {AT as CHART_AT, mockBackends as mockChart} from './support/chart-fixtures';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-1951 (live FAIL 26 Oct 15:07, tester phone Samsung A04e: 384 CSS px wide, touch): the header page tabs measured
// ~38 px and the Charts indicator chips (VWAP, EMA 20) ~34 px. Root cause: there was no shared touch rule, only
// per-module copies that lost to stronger selectors (the comfort density floor, 36 px) or did not exist (ui-tab). Now one
// rule (lib/ui-core/ui.css, token --touch-target = layout.json touchTarget) sizes every control on a coarse pointer.
// SIMULATED backends, fixed clock, touch emulation at 384x800. Behaviour only (getBoundingClientRect), no screenshots.
// Fails on the old CSS: page tabs, chips, card buttons and header buttons are under 44 px.
const TAP = LAYOUT.touchTarget;
const SIZE = {width: 384, height: 800};
const CONTROLS = "a[href], button, summary, select, input:not([type='hidden']):not([type='checkbox']):not([type='radio']), [role='button'], [role='tab'], [role='switch'], [role='menuitem'], [role='menuitemradio'], [role='menuitemcheckbox']";

/** Every visible control under `scope` that is smaller than the tap floor (an inline text link inside prose is exempt:
 *  it is a line of text, not a box) or cut by a clipping parent in its tap height. */
async function misses(page: Page, scope = 'body') {
  return page.evaluate(({scope, sel, tap}) => {
    const out: string[] = [];
    let count = 0;
    for (const el of document.querySelectorAll<HTMLElement>(`${scope} :is(${sel})`)) {
      if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) continue;
      if (getComputedStyle(el).display === 'inline') continue;   // a link in a sentence
      if (el.closest('.ui-sr, [aria-hidden="true"]')) continue;
      count += 1;
      const name = `${el.tagName.toLowerCase()} "${(el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 30)}"`;
      // T-2157 (owner 29 Oct): a chip, badge or label that is a link or button keeps the WCAG 2.5.8 AA floor of 24 px, not 44
      const floor = el.matches('.ui-chip, [data-chip], .ui-badge') ? 24 : tap;
      if (r.height < floor - 0.5 || r.width < floor - 0.5) out.push(`${name} ${Math.round(r.width)}x${Math.round(r.height)}`);
      // a clipping parent cuts the control; a fixed box escapes the clipping of every parent above it
      for (let p = el.parentElement, escaped = getComputedStyle(el).position === 'fixed'; p && p !== document.body && !escaped; p = p.parentElement) {
        const cs = getComputedStyle(p);
        escaped = cs.position === 'fixed';
        if (cs.overflowY === 'auto' || cs.overflowY === 'scroll') break;   // inside a scroller: reached by scrolling
        if (cs.overflowY !== 'hidden' && cs.overflowY !== 'clip') continue;
        const pr = p.getBoundingClientRect();
        const inside = r.bottom > pr.top && r.top < pr.bottom;
        if (inside && (r.top < pr.top - 0.5 || r.bottom > pr.bottom + 0.5)) { out.push(`${name} cut by its box (${Math.round(r.height)} px in ${Math.round(pr.height)} px)`); break; }
      }
    }
    return {count, out};
  }, {scope, sel: CONTROLS, tap: TAP});
}

async function expectAllTappable(page: Page, scope = 'body', min = 1) {
  expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches), 'the phone has a coarse pointer').toBe(true);
  const {count, out} = await misses(page, scope);
  expect(count, `controls measured in ${scope}`).toBeGreaterThanOrEqual(min);
  expect(out, `every visible control in ${scope} is at least ${TAP} px both ways`).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth), 'no sideways page scroll').toBeLessThanOrEqual(SIZE.width);
}

test.describe('T-1951 one touch-target floor on a phone (coarse pointer, 384x800)', () => {
  test.use({hasTouch: true, isMobile: true, viewport: SIZE});

  test('Dashboard: the shell header, page links and every card control are 44 px touch targets', async ({page}) => {
    await page.clock.setFixedTime(new Date(DASH_AT));
    await mockDashboard(page, MONITOR, undefined, DASH_AT);
    await page.goto('/dashboard');
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
    await expect(page.locator('.ui-card').first()).toBeVisible();
    await expectAllTappable(page, '[data-testid="shell-header"]', 8);   // the page links, Refresh and ?
    await expectAllTappable(page, 'body', 20);
  });

  test('Charts: the toolbar switches (VWAP, EMA 20 ...), the pick bar and the toolbar are 44 px touch targets', async ({page}) => {
    await page.clock.setFixedTime(new Date(CHART_AT));
    await mockChart(page);
    await page.goto('/chart');
    await expect(page.getByTestId('live-chart-frame').getByRole('heading', {level: 2})).toBeVisible({timeout: 60_000});
    const quick = page.getByTestId('live-chart-toggles');
    // T-2507 D: the switches sit in three menus (Lines, Indicators, Options lines); the menu heads are touch targets too
    await expectAllTappable(page, '[data-testid="live-chart-toggles"]', 3);
    for (const group of ['lines', 'indicators', 'oi']) await quick.locator(`[data-toggle-group="${group}"] > summary`).click();
    await expect(quick.getByRole('button', {name: /VWAP/})).toBeVisible();
    await expectAllTappable(page, '[data-testid="live-chart-toggles"]', 20);
    await expectAllTappable(page, '[data-testid="chart-pick-bar"]', 5);
    await expectAllTappable(page, 'body', 20);
  });

  test("Shell: a page's own tabs and the help menu actions are 44 px touch targets", async ({page}) => {
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.goto('/backtesting');
    const tabs = page.getByTestId('page-tabs');
    await expect(tabs.getByRole('link', {name: 'Paper', exact: true})).toBeVisible();
    await expectAllTappable(page, '[data-testid="page-tabs"]', 5);
    await page.getByTestId('shell-header').getByRole('button', {name: 'Help menu', exact: true}).click();
    await expect(page.getByRole('button', {name: 'Compact', exact: true})).toBeVisible();
    await expectAllTappable(page, '[data-testid="shell-header"]', 14);
  });
});
