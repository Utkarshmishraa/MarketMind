import {expect, test, type Page} from './support/test';
import {AT, mockBackends} from './support/chart-fixtures';
import {afterLayoutPaint, boxOf, expectSameSize, type Box} from './support/layout-relations';

// T-2118 (owner 28 Oct, docs/reviews/2026-10-28-ui-rethink.md B10): Charts gets the space. On a phone one chart fills the
// width and the side information (symbol list, session, levels, notes) folds under it; on a laptop the chart keeps most
// of the width. Changing the timeframe and then scrolling or panning the chart never breaks the page: the chart owns its
// touch area (horizontal drag pans it; touch-action / overscroll-behavior keep the gesture inside it), the page scrolls
// outside it, the document itself never moves and the chart keeps its size. SIMULATED backends, fixed clock, relations
// only. Fails on the old code (phone chart 85 % of the width, the symbol list above the chart, the context cards open
// under it, and a pan gesture on the chart scrolled the page).

async function openChart(page: Page, width: number, height: number) {
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart');
  await expect(page.getByTestId('live-chart-legend')).toContainText('closed', {timeout: 60_000});
  await page.addStyleTag({content: 'nextjs-portal { display: none !important; }'});   // dev-only error overlay
  await afterLayoutPaint(page);
}

/** The element that scrolls the page around the chart, and the document's own scroll. */
async function scrollState(page: Page) {
  return page.evaluate(() => {
    const frame = document.querySelector<HTMLElement>('[data-testid="live-chart-frame"]')!;
    let el: HTMLElement | null = frame.parentElement;
    while (el && !(/(auto|scroll)/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 1)) el = el.parentElement;
    const doc = document.scrollingElement as HTMLElement;
    return {scroller: el ? (el.id || el.className.slice(0, 40)) : 'document', top: el ? el.scrollTop : doc.scrollTop,
      docTop: el ? doc.scrollTop : 0, docLeft: doc.scrollLeft, docWide: doc.scrollWidth > innerWidth + 1};
  });
}

async function changeTimeframe(page: Page, to: string) {
  await page.getByTestId('live-chart-timeframe').selectOption(to);
  await expect(page.getByTestId('paired-chart')).toHaveAttribute('data-timeframe', to);
  await expect(page.getByTestId('live-chart-legend')).toContainText(to === '5minute' ? '5m' : '15m');
  await expect(page.getByTestId('chart')).not.toHaveAttribute('data-first-load', /.+/, {timeout: 30_000});
  await afterLayoutPaint(page);
}

test.describe('phone', () => {
  test.use({hasTouch: true, isMobile: true});

  test('T-2118 phone 384x800: the chart fills the width, side info folds under it, timeframe + pan never moves the page', async ({page}) => {
    await openChart(page, 384, 800);
    const frame = page.getByTestId('live-chart-frame');
    const f = await boxOf(frame, 'chart frame');
    expect(f.width, `the chart fills the phone width (${Math.round(f.width)} of 384 px)`).toBeGreaterThanOrEqual(384 * 0.9);
    const content = await page.evaluate(() => {
      const el = document.querySelector<HTMLElement>('[data-ui-page="Charts"]')!; const cs = getComputedStyle(el);
      return el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    });
    expect(f.width, `the chart is the full width of the content area (${Math.round(f.width)} of ${Math.round(content)} px)`).toBeGreaterThanOrEqual(content - 1);
    expect(f.x).toBeGreaterThanOrEqual(0);
    expect(f.x + f.width).toBeLessThanOrEqual(384 + 1);
    // the symbol list and the context fold under the chart
    const rail = await boxOf(page.locator('nav[aria-label="Symbols"]'), 'symbol list');
    const context = await boxOf(page.locator('aside[aria-label="Context"]'), 'context');
    expect(rail.y, 'the symbol list is under the chart').toBeGreaterThanOrEqual(f.y + f.height - 1);
    expect(context.y, 'the context is under the chart').toBeGreaterThanOrEqual(f.y + f.height - 1);
    const fold = page.getByRole('button', {name: 'Trade levels, high-low and ideas'});   // T-2507 D: the context's cards
    await expect(fold).toHaveAttribute('aria-expanded', 'false');
    await expect(page.getByTestId('live-chart-session-facts')).toBeHidden();
    await fold.tap();
    await expect(fold).toHaveAttribute('aria-expanded', 'true');
    await expect(page.getByTestId('live-chart-session-facts')).toBeVisible();
    const touchAction = await frame.evaluate(el => ({action: getComputedStyle(el).touchAction, overscroll: getComputedStyle(el).overscrollBehaviorX}));
    expect(touchAction.action, 'vertical swipes scroll the page, horizontal ones belong to the chart').toBe('pan-y');
    expect(touchAction.overscroll, 'a pan at the chart edge never drags the page sideways').toBe('contain');

    // change the timeframe, then pan the chart with a finger and the wheel
    await frame.scrollIntoViewIfNeeded();
    const before = await boxOf(frame, 'chart frame before');
    const start = await scrollState(page);
    expect(start.docTop + start.docLeft, 'the document itself never scrolls').toBe(0);
    await changeTimeframe(page, '5minute');
    expectSameSize(before, await boxOf(frame, 'chart frame after the timeframe change'), 'the chart keeps its size after a timeframe change');
    const cdp = await page.context().newCDPSession(page);
    const fb = await boxOf(frame, 'chart frame');
    await cdp.send('Input.synthesizeScrollGesture', {x: Math.round(fb.x + fb.width / 2), y: Math.round(fb.y + Math.min(fb.height, 300) / 2),
      xDistance: -160, yDistance: 0, gestureSourceType: 'touch', speed: 1200});
    await page.mouse.move(fb.x + fb.width / 2, fb.y + 60);
    await page.mouse.wheel(0, 120);
    await afterLayoutPaint(page);
    const panned = await scrollState(page);
    expect(panned.docLeft, 'a horizontal pan on the chart never scrolls the document sideways').toBe(0);
    expect(panned.docTop, 'the document stays at the top').toBe(0);
    expect(panned.docWide, 'nothing wider than the phone').toBe(false);
    expectSameSize(before, await boxOf(frame, 'chart frame after the pan'), 'the chart keeps its size after a pan');

    // the page still scrolls outside the chart (from the toolbar above it, the page at its top)
    await page.evaluate(() => { const el = document.getElementById('shell-content'); if (el) el.scrollTop = 0; });
    const toolbar = await boxOf(page.getByTestId('live-chart-toolbar'), 'chart toolbar');
    const ready = await scrollState(page);
    // (headless Chromium does not scroll a page by a synthesized touch swipe, so the wheel stands in for it here)
    await page.mouse.move(toolbar.x + 8, toolbar.y + toolbar.height / 2);
    await page.mouse.wheel(0, 220);
    await expect.poll(async () => (await scrollState(page)).top, {message: `the page (${ready.scroller}) scrolls outside the chart`}).toBeGreaterThan(ready.top);
    expect((await scrollState(page)).docLeft).toBe(0);
    await changeTimeframe(page, '15minute');
    expectSameSize(before, await boxOf(frame, 'chart frame back on 15m'), 'the chart keeps its size back on 15m');
  });
});

test('T-2118 laptop 1366x768: the chart gets the space and keeps its size through a timeframe change and wheel use', async ({page}) => {
  await openChart(page, 1366, 768);
  const frame = page.getByTestId('live-chart-frame');
  const grid = await boxOf(page.locator('nav[aria-label="Symbols"]').locator('xpath=..'), 'chart grid');
  const before: Box = await boxOf(frame, 'chart frame');
  // the owner's 5 Nov wider left menu (320 px at 1366, ba8d238f7) beside the context column (18 %) leaves the chart about
  // 56 % of the grid, so the old 60 % could no longer hold: the chart takes ALL the width the two side columns leave,
  // is the widest column, and more than half of the grid
  const rail = await boxOf(page.locator('nav[aria-label="Symbols"]'), 'symbol rail');
  const context = await boxOf(page.locator('aside[data-side="context"]'), 'context column');
  const gaps = await page.locator('nav[aria-label="Symbols"]').locator('xpath=..').evaluate(g => 2 * (parseFloat(getComputedStyle(g).columnGap) || 0));
  const column = await boxOf(page.locator('section[aria-label="Chart"]'), 'chart column');
  expect(column.width, 'the chart column takes all the width the side columns leave').toBeGreaterThanOrEqual(grid.width - rail.width - context.width - gaps - 2);
  expect(before.width, 'the chart fills its column').toBeGreaterThanOrEqual(column.width - 32);
  expect(before.width, 'the chart is the widest column').toBeGreaterThan(Math.max(rail.width, context.width));
  expect(before.width / grid.width, 'the chart takes most of the width').toBeGreaterThan(0.5);
  expect(before.height, 'no tiny chart area').toBeGreaterThanOrEqual(400);
  // the fold toggle is a phone control: the context cards are open beside the chart
  await expect(page.getByRole('button', {name: 'Session, levels and symbol notes'})).toBeHidden();
  await expect(page.getByTestId('live-chart-session-facts')).toBeVisible();

  await changeTimeframe(page, '5minute');
  expectSameSize(before, await boxOf(frame, 'after the timeframe change'), 'the chart keeps its size');
  await page.mouse.move(before.x + before.width / 2, before.y + before.height / 3);
  await page.mouse.wheel(0, 300);                     // plain wheel: never consumed by the chart
  await page.keyboard.down('Control'); await page.mouse.wheel(0, -200); await page.keyboard.up('Control');   // zoom
  await page.mouse.down(); await page.mouse.move(before.x + before.width / 2 - 120, before.y + before.height / 3, {steps: 4}); await page.mouse.up();   // drag pan
  await afterLayoutPaint(page);
  expectSameSize(before, await boxOf(frame, 'after wheel and drag'), 'the chart keeps its size after wheel and drag');
  const doc = await page.evaluate(() => {
    const d = document.scrollingElement as HTMLElement;
    return {top: d.scrollTop, left: d.scrollLeft, tall: d.scrollHeight > innerHeight + 1, wide: d.scrollWidth > innerWidth + 1};
  });
  expect(doc, 'the document never scrolls or grows').toEqual({top: 0, left: 0, tall: false, wide: false});
});
