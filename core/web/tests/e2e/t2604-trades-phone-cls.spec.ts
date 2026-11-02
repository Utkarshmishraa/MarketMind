import {test, expect, type Page} from './support/test';
import {NOW, mockTrades} from './support/trades-fixtures';

// T-2604 (tester phone A04e, 384x723, 1 Nov 2026): Trades jumped as its reads landed (CLS 0.33; every other page
// 0.003-0.04). Cause (layout-shift sources, below): on a phone the list sits above the trade's cards; while the trades
// were read the list was one "Reading your trades…" line, so the list footer and the card column were on screen, and
// the arriving list pushed them down out of view (0.19 in this mock). Now the loading line holds the screen on a phone.
// SIMULATED reads (support/trades-fixtures), fixed clock; the reads land late, one after the other, as on the phone.
async function watchShifts(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as {__cls: number; __shifts: Array<{v: number; src: string[]}>};
    w.__cls = 0; w.__shifts = [];
    const name = (n: Node | null) => {
      if (!n || n.nodeType !== 1) return String(n && n.nodeName);
      const e = n as Element;
      return `${e.tagName.toLowerCase()}${e.getAttribute('data-testid') ? `[${e.getAttribute('data-testid')}]` : ''}`;
    };
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as Array<{hadRecentInput: boolean; value: number;
        sources: Array<{node: Node | null; previousRect: DOMRectReadOnly; currentRect: DOMRectReadOnly}>}>) {
        if (e.hadRecentInput) continue;
        w.__cls += e.value;
        w.__shifts.push({v: Number(e.value.toFixed(4)), src: (e.sources || []).map(s => `${name(s.node)} y${Math.round(s.previousRect.y)}->${Math.round(s.currentRect.y)}`)});
      }
    }).observe({type: 'layout-shift', buffered: true});
  });
}

const CASES = [['your trades', {}], ['no trades today', {positions: {items: [], day: null}, trades: {items: [], totals: null}}]] as const;

for (const [what, reads] of CASES) {
  test(`T-2604 Trades at 384x723 does not jump while its reads land (${what})`, async ({page}) => {
    test.setTimeout(90_000);
    await page.clock.setFixedTime(NOW);
    await watchShifts(page);
    await mockTrades(page, reads);
    const late = (ms: number) => async (r: {fallback: () => Promise<void>}) => { await new Promise(res => setTimeout(res, ms)); return r.fallback(); };
    await page.route('**/api/trades/personal/positions*', late(900));
    await page.route('**/api/trades/personal/closed*', late(1500));
    await page.setViewportSize({width: 384, height: 723});
    await page.goto('/personal-trades');
    await expect(page.getByTestId('pt-today-sections')).toBeVisible({timeout: 30_000});
    await expect(page.getByTestId('personal-list-skeleton')).toHaveCount(0);
    await page.waitForTimeout(500);   // let the cards below the list settle after the last read
    const {cls, shifts} = await page.evaluate(() => {
      const w = window as unknown as {__cls: number; __shifts: unknown};
      return {cls: w.__cls, shifts: w.__shifts};
    });
    expect(cls, `layout shift while Trades loads on a phone: ${JSON.stringify(shifts)}`).toBeLessThanOrEqual(0.05);   // old code: 0.19
  });
}
