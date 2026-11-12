import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {ALERTS_VIEW, SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-2605 (tester phone A04e, 1 Nov 2026): two taps under 44 px on a phone. The market strip's Ready chip (every page)
// was 42x24 and News' "NSE-linked only" checkbox 16x16. Each now has a 44 px touch AREA without changing its look (the
// chip keeps the WCAG 24 px chip size T-2157 allows; an invisible box around it takes the tap). This measures what a
// finger hits: from the control's centre, how far up, down, left and right a tap still lands on it (elementFromPoint,
// its label counting for a checkbox). Old code: Ready 24 px tall, the checkbox 16 x 16. SIMULATED backends, fixed clock.
const TAP = LAYOUT.touchTarget;
const FLOOR = TAP - 1;   // the walk samples whole pixels from a half-pixel centre: a 44 px box measures 43 or 44

/** The tappable extent (px) of every visible control matching `sel`: {name, w, h}. A checkbox's label counts. */
async function hitAreas(page: Page, sel: string) {
  return page.evaluate((sel) => {
    const out: Array<{name: string; w: number; h: number}> = [];
    for (const el of document.querySelectorAll<HTMLElement>(sel)) {
      if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) continue;
      const owner = el.closest('label') || el;
      const hits = (x: number, y: number) => {
        const at = document.elementFromPoint(x, y);
        return Boolean(at && (at === el || el.contains(at) || owner.contains(at)));
      };
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const reach = (dx: number, dy: number) => { let n = 0; while (n < 80 && hits(cx + dx * (n + 1), cy + dy * (n + 1))) n += 1; return n; };
      out.push({name: (el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 40),
        w: reach(-1, 0) + reach(1, 0) + 1, h: reach(0, -1) + reach(0, 1) + 1});
    }
    return out;
  }, sel);
}

test.describe('T-2605 44 px touch areas on a phone (coarse pointer, 384x800)', () => {
  test.use({hasTouch: true, isMobile: true, viewport: {width: 384, height: 800}});

  test('the strip\'s Ready chip and News\' NSE-linked only box take a 44 px tap; every strip control does', async ({page}) => {
    test.setTimeout(90_000);
    await page.clock.setFixedTime(SHELL_NOW);
    // no waiting critical alert: its notice lies over the strip (T-2160) and would take the taps measured here
    await mockShell(page, {alerts: {...ALERTS_VIEW, alerts: [], alerts_derived: [], active: [], queue: {items: []}}});
    await page.goto('/news');
    // owner 4 Nov 2026: the status chips are in the header (StatusChips); on a touch phone each link chip is a full tap tall
    // T-3410: Ready moved into the Status details; the row's tap targets are the Kite chip and the Status button
    const ready = page.getByTestId('status-chips').locator('[data-control="status-why"]');
    await expect(ready).toBeVisible({timeout: 30_000});
    const strip = await hitAreas(page, '[data-testid="status-chips"] :is(a[href], button, [role="button"])');
    expect(strip.length, 'strip controls measured').toBeGreaterThanOrEqual(2);
    expect(strip.filter(c => c.w < FLOOR || c.h < FLOOR), 'every strip control takes a 44 px tap').toEqual([]);   // old: Ready 24 tall
    const check = page.getByRole('checkbox', {name: 'Only stories linked to Indian stocks'});
    await expect(check).toBeVisible({timeout: 30_000});
    const boxes = await hitAreas(page, 'input[type="checkbox"], input[type="radio"]');
    expect(boxes.length, 'checkboxes measured').toBeGreaterThanOrEqual(1);
    expect(boxes.filter(c => c.w < FLOOR || c.h < FLOOR), 'every checkbox takes a 44 px tap').toEqual([]);   // old: 16 x 16
    // the larger area still works: a tap at the edge of the label toggles the box
    const label = (await check.locator('xpath=..').boundingBox())!;
    const before = await check.isChecked();
    await page.touchscreen.tap(label.x + label.width / 2, label.y + 2);
    await expect(check).toBeChecked({checked: !before});
  });
});
