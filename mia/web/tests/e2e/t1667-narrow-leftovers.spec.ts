import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {NOW, mockTrades} from './support/trades-fixtures';
import {type DeskFixture, noFramedDeskPaths, openNew, readyNew, startDeskFixture} from './support/react-desk';

// T-1667 (851 px leftovers of T-1643): (1) the Desk's case pane was squeezed beside the layout's 400 px list (the Desk kept
// --list-w as set); now the list gives way down to its narrowest (Desk.module.css --desk-listw-min) so the case pane gets
// the room. (2) A KPI's change words ("50 % won") shrank to 0 px; now they show whole or not at all. (3) --card-min-w is
// a layout value (mia/config/ui/layout.json cardMinW), not a literal in ui.css. SIMULATED fixtures, fixed clocks.
// Fails on the old code: list 400 px at 851; a change span narrower than its words; no cardMinW in the layout.
const W = 851, H = 900;

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.use({timezoneId: 'Asia/Kolkata'});

test(`T-1667 Desk at ${W} px: the list gives way to the case pane, and returns to the layout width when wide`, async ({page}) => {
  await page.setViewportSize({width: W, height: H});
  await openNew(page, fx);
  await readyNew(page);
  const list = page.locator('[data-testid="react-desk"] .ui-list');
  // the narrowest list (340) leaves the case pane every pixel the window can spare; the old 400 px list did not
  await expect.poll(() => list.evaluate(n => Math.round(n.getBoundingClientRect().width))).toBe(340);
  const grip = await page.getByTestId('desk-listgrip').boundingBox();
  const box = await list.boundingBox();
  expect(Math.abs(grip!.x - (box!.x + box!.width)), 'the grip follows the fitted list').toBeLessThan(12);
  await page.setViewportSize({width: 1920, height: 1080});
  await expect.poll(() => list.evaluate(n => Math.round(n.getBoundingClientRect().width))).toBeGreaterThan(340);
  noFramedDeskPaths(fx);
});

async function kpiChanges(page: Page) {
  return page.locator('.ui-kpis > .ui-kpi:not([data-kpi-hidden]) .ui-kpi-change').evaluateAll(els => els.filter(el => (el.textContent || '').trim()).map(el => {
    const line = (el.parentElement as HTMLElement).getBoundingClientRect(), r = el.getBoundingClientRect();
    return {text: (el.textContent || '').trim(), width: Math.round(r.width), need: (el as HTMLElement).scrollWidth,
      shown: r.top < line.bottom - 1, inside: r.bottom <= line.bottom + 1 && r.right <= line.right + 1};
  }));
}

test(`T-1667 Trades at ${W} px: each KPI change is whole or not shown, never cut to nothing`, async ({page}) => {
  await mockTrades(page);
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: W, height: H});
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  const changes = await kpiChanges(page);
  expect(changes.length, 'the strip has change words to check').toBeGreaterThan(0);
  for (const c of changes) {
    expect(c.width, `"${c.text}" is never squeezed (${c.width} of ${c.need} px)`).toBeGreaterThanOrEqual(c.need - 1);
    if (c.shown) expect(c.inside, `"${c.text}" is drawn whole inside its KPI`).toBe(true);
  }
});

test('T-1667 the card grid reads its narrowest card width from the layout config', async ({page}) => {
  await mockTrades(page);
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: W, height: H});
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.getByTestId('trade-row').first().click();
  await expect(page.locator('.ui-grid').first()).toBeVisible();
  expect(LAYOUT.cardMinW).toBeGreaterThan(0);
  const v = await page.locator('.ui-grid').first().evaluate(el => getComputedStyle(el).getPropertyValue('--card-min-w').trim());
  expect(v).toBe(`${LAYOUT.cardMinW}px`);
});
