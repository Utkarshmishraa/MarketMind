import {test, expect} from './support/test';
import {type DeskFixture, openNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1607 (5): the old Desk's phone boot hold (T-937, desk-v2-cases.cjs 'T-937') in the React Desk. On a phone the Desk is
// laid out hidden under a "Loading desk…" mask until every source it reads at load answered once, then shown in one frame
// at its settled geometry (the Desk's boot layout shift 0); never the 8 s timeout when the sources answer; wider screens never hold.
// Fails on the old React Desk: no mask, the list drew at once and moved as the late answers landed (no data-boot at all).
// SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({timezoneId: 'Asia/Kolkata'});

test('phone 390x844: the Desk waits under its loading mask for a slow source, then shows once (ready, boot CLS 0)', async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.addInitScript(() => {
    const w = window as unknown as {__cls: number; __boots: string[]; __shifts: string[]};
    w.__cls = 0; w.__boots = []; w.__shifts = [];
    const name = (n: Node | null) => (n instanceof Element ? `${n.tagName}[${n.getAttribute('data-testid') || n.className || ''}]` : '?');
    try {
      new PerformanceObserver(l => {
        for (const e of l.getEntries() as unknown as {hadRecentInput: boolean; value: number; sources: {node: Node | null}[]}[]) {
          // the Desk's own shifts (the shell's status chips settle on their own; not this page's boot)
          if (e.hadRecentInput || !e.sources.some(x => x.node instanceof Element && x.node.closest('[data-testid="react-desk"]'))) continue;
          w.__cls += e.value;
          w.__shifts.push(`${e.value.toFixed(4)} ${e.sources.map(x => name(x.node)).join(',')} ${document.querySelector('[data-testid="react-desk"]')?.getAttribute('data-boot') || 'none'}`);
        }
      }).observe({type: 'layout-shift', buffered: true});
    } catch { /* no API */ }
    new MutationObserver(() => {
      const b = document.querySelector('[data-testid="react-desk"]')?.getAttribute('data-boot');
      if (b && w.__boots[w.__boots.length - 1] !== b) w.__boots.push(b);
    }).observe(document, {subtree: true, childList: true, attributes: true, attributeFilter: ['data-boot']});
  });
  let releaseWatch!: () => void;
  const watchHeld = new Promise<void>(r => { releaseWatch = r; });
  await openNew(page, fx, {override: async u => {
    if (!u.pathname.endsWith('/desk/watch')) return undefined;
    await watchHeld;   // the NIFTY watch answers late
    return (await fetch(`${fx.base}/api/orchestrator/desk/watch`)).json();
  }});
  const desk = page.getByTestId('react-desk');
  await expect(desk).toHaveAttribute('data-boot', 'hold');
  await expect(page.getByTestId('desk-bootmask')).toContainText('Loading desk…');
  await expect(page.getByTestId('desk-phone-tabs')).toBeHidden();   // drawn, but hidden under the mask
  releaseWatch();
  await expect(desk).toHaveAttribute('data-boot', 'ready');
  await expect(page.getByTestId('desk-bootmask')).toHaveCount(0);
  await expect(page.getByTestId('desk-phone-tabs')).toBeVisible();
  await expect(page.locator('[data-testid="desk-list"] [data-testid="desk-row"]').first()).toBeVisible();
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  const v = await page.evaluate(() => { const w = window as unknown as {__cls: number; __boots: string[]}; return {__cls: w.__cls, __boots: [...w.__boots], shifts: [...(w as unknown as {__shifts: string[]}).__shifts]}; });
  expect(v.__boots).toEqual(['hold', 'ready']);   // never 'timeout'
  expect(v.__cls, v.shifts.join(' | ')).toBeLessThan(0.001);
});

test('1366x768: no boot hold', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await openNew(page, fx);
  await expect(page.locator('[data-testid="react-desk"] [data-testid="desk-row"]').first()).toBeVisible();
  await expect(page.getByTestId('react-desk')).toHaveAttribute('data-boot', 'off');
  await expect(page.getByTestId('desk-bootmask')).toHaveCount(0);
});
