import {test, expect} from './support/test';
import {NOW, OPEN_A, POSITIONS, mockTrades} from './support/trades-fixtures';

// T-1537 (dataviz review 23 Oct, proposal 12): the trade file's price ladder put "Invalidation 22,391.11", a NIFTY index
// level, in the rows under the "Level · premium ₹" header, so an index level read like an option premium. Now the ladder
// has one unit per column: premium rungs under the premium ₹ header, the invalidation in its own section headed by the
// underlying and its unit (index points, or the spot ₹ for a stock). Labels stay on one line. SIMULATED fixtures, fixed
// clock, 1366 and a 390 phone. Fails on the old ladder (one list, the invalidation under the premium header).
const NIFTY = {...OPEN_A, id: 'N1', underlying: 'NIFTY', option_type: 'CE', display_name: 'NIFTY 3rd w NOV 22500 CE (SIMULATED)', tradingsymbol: 'NIFTY26N1022500CE',
  levels: {...OPEN_A.levels, underlying_invalidation: 22391.11}};
const POS = {...POSITIONS, items: [NIFTY, OPEN_A]};

for (const [w, h] of [[1366, 768], [390, 844]] as const) {
  for (const c of [{row: 'NIFTY 3rd w NOV 22500 CE', head: 'NIFTY level · index pts', value: '22,391.11'}, {row: 'KALYANKJIL', head: 'KALYANKJIL level · spot ₹', value: '520.00'}]) {
    test(`T-1537 at ${w}x${h}, ${c.row}: the invalidation sits in its own underlying section with its unit, labels on one line`, async ({page}) => {
      await mockTrades(page, {positions: POS});
      await page.clock.setFixedTime(NOW);
      await page.setViewportSize({width: w, height: h});
      await page.goto('/personal-trades');
      await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
      await page.getByTestId('lane-open').getByTestId('trade-row').filter({hasText: c.row}).click();
      const ladder = page.locator('[data-card="targets"]').getByTestId('price-ladder');
      await ladder.scrollIntoViewIfNeeded();
      await expect(ladder).toBeVisible();
      // FUNCTIONAL: the premium rungs and the underlying level are in separate sections, each under its own unit
      const premium = ladder.getByTestId('ladder-premium');
      await expect(ladder.locator('> div').first()).toContainText('Level · premium ₹');
      for (const key of ['t1', 'now', 'entry', 'stop']) await expect(premium.getByTestId(`ladder-${key}`), key).toHaveCount(1);
      await expect(premium.getByTestId('ladder-invalid'), 'no underlying level under the premium header').toHaveCount(0);
      await expect(ladder.getByTestId('ladder-underlying-head')).toContainText(c.head);
      const inv = ladder.getByTestId('ladder-underlying').getByTestId('ladder-invalid');
      await expect(inv).toContainText('Invalidation');
      await expect(inv).toContainText(c.value);
      // the section header sits between the last premium rung and the invalidation
      const yHead = await ladder.getByTestId('ladder-underlying-head').evaluate(e => e.getBoundingClientRect().top);
      const yLast = await premium.locator('li').last().evaluate(e => e.getBoundingClientRect().bottom);
      const yInv = await inv.evaluate(e => e.getBoundingClientRect().top);
      expect(yHead, 'header below the premium rungs').toBeGreaterThanOrEqual(yLast - 1);
      expect(yInv, 'invalidation below its header').toBeGreaterThan(yHead);
      // UX: no level label wraps or is cut
      const bad = await ladder.locator('li > span:nth-child(2), [data-testid="ladder-underlying-head"] span').evaluateAll(els => els.flatMap(e => {
        const lh = parseFloat(getComputedStyle(e).lineHeight) || 16;
        return e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().height > lh * 1.5 ? [`${e.textContent} ${e.scrollWidth}>${e.clientWidth} h ${e.getBoundingClientRect().height}`] : [];
      }));
      expect(bad, 'wrapped or cut labels').toEqual([]);
    });
  }
}
