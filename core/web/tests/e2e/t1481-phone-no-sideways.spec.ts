import {test, expect, type Page} from './support/test';
import {settle} from './support/visible-text';
import {PAGES} from './support/sweep-pages';
import {expectInside, viewport} from './support/layout-relations';
import LAYOUT from '../../lib/ui-layout.js';

// T-1481 (design review 23 Oct, A8 / ticket 7): at phone width the Dashboard, Trades and News screens scrolled sideways
// inside the page (screen container 380 px wide holding 722-771 px of content; the KPI strip pushed it wider). A trader
// on a phone must never pan sideways to read a page: the document and every box in the page fit the viewport, and the
// only thing that may scroll sideways is a data
// table's own scroll box (T-1081; T-2173: the KPI strip wraps into rows). SIMULATED data, fixed clock, at the phone and laptop sizes.
const MINE = ['Dashboard', 'Trades › Today', 'Trades › History', 'Holdings', 'News › India', 'News › World'];
const VIEWS = PAGES.filter(p => MINE.includes(p.name));

type Problem = string;

/** Everything in the page area that is wider than the viewport, or scrolls sideways when it is not allowed to. */
async function sideways(page: Page): Promise<{doc: number; vw: number; problems: Problem[]}> {
  return page.evaluate(() => {
    const vw = innerWidth;
    // only a data table's own scroll box (T-1081) may scroll sideways; T-2173: the KPI strip wraps, it no longer pans
    const root = document.querySelector('[data-shell="app"] .app-content') || document.body;
    const pageLevel = (b: Element) => b === root || b.matches('main, .ui-page, .ui-content, .ui-main, .ui-grid, .app-content');
    const scroller = (el: Element) => (!pageLevel(el) && /(auto|scroll)/.test(getComputedStyle(el).overflowX) && !!el.querySelector('table'));
    const fits = (el: Element) => { const b = el.getBoundingClientRect(); return b.left >= -1 && b.right <= vw + 1; };
    const name = (el: Element) => `${el.tagName.toLowerCase()}${el.getAttribute('data-card') ? `[data-card=${el.getAttribute('data-card')}]` : ''}${el.getAttribute('data-testid') ? `[data-testid=${el.getAttribute('data-testid')}]` : ''}.${String(el.className).slice(0, 50)}${el.closest('[data-card]') ? ` in card ${el.closest('[data-card]')!.getAttribute('data-card')}` : ''} "${(el.textContent || '').trim().slice(0, 30)}"`;
    const problems: string[] = [];
    for (const el of [root, ...root.querySelectorAll('*')]) {
      if (!(el instanceof HTMLElement) || el.getClientRects().length === 0) continue;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || el.closest('.ui-drawer:not([data-open="true"])')) continue;   // a closed drawer waits off screen
      // a box that scrolls sideways
      if (/(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1 && !scroller(el)) {
        problems.push(`${name(el)} scrolls sideways: ${el.scrollWidth} px of content in ${el.clientWidth} px`);
      }
      // a box that sticks out of the viewport: fine inside an allowed scroll box that fits the screen, or text cut by a box
      // of its own that fits (a one-line row's ellipsis); never a control, and never cut only by the page itself (main,
      // the template page, the shell's content area), which loses it off the right edge unseen
      const r = el.getBoundingClientRect();
      if (r.width > 0 && !fits(el)) {
        let inScroller = false;
        for (let a = el.parentElement; a && a !== root; a = a.parentElement) if (scroller(a) && fits(a)) { inScroller = true; break; }
        let box: HTMLElement | null = el.parentElement;
        while (box && !pageLevel(box) && getComputedStyle(box).overflowX === 'visible') box = box.parentElement;
        const cut = !!box && !pageLevel(box) && fits(box) && !el.matches('button, a[href], input, select');   // a control is never cut off
        if (!inScroller && !cut) problems.push(`${name(el)} is ${Math.round(r.width)} px wide from x=${Math.round(r.left)} in a ${vw} px screen`);
      }
    }
    return {doc: document.scrollingElement!.scrollWidth, vw, problems: [...new Set(problems)].slice(0, 20)};
  });
}

for (const size of [LAYOUT.viewports.phone, LAYOUT.viewports.laptop]) {
  for (const p of VIEWS) {
    test(`T-1481 ${p.name} at ${size.w}x${size.h}: never scrolls sideways; the KPI strip wraps on the screen`, async ({page}) => {
      test.setTimeout(90_000);
      await page.setViewportSize({width: size.w, height: size.h});
      await page.clock.setFixedTime(new Date(p.when));
      await p.mock(page);
      await page.goto(p.path);
      await settle(page);
      const m = await sideways(page);
      expect(m.doc, `${p.name}: the document is no wider than the screen`).toBeLessThanOrEqual(m.vw);
      expect(m.problems, `${p.name}: boxes wider than the screen`).toEqual([]);
      // the KPI strip stays inside the screen (T-2173: it wraps into rows on the phone)
      const strip = page.locator('.ui-kpis').first();
      if (await strip.count()) {
        await expectInside(strip, viewport(page), `${p.name}: the KPI strip starts and ends on screen`, 'x');
      }
      // labels stay readable: no visible KPI label cut to nothing. A short label shown whole ("Feed", narrower than 40 px
      // since the tile's "?" mark left it, owner 10 Nov 2026) is read in full; a cut label keeps over 40 px
      for (const label of await page.locator('.ui-kpi:not([data-kpi-hidden]) .ui-kpi-label').all()) {
        if (!(await label.isVisible())) continue;
        const box = await label.evaluate(e => ({whole: e.scrollWidth <= e.clientWidth + 1, w: e.getBoundingClientRect().width, text: e.textContent}));
        expect((box.whole && box.w > 0) || box.w > 40, `${p.name}: the KPI label "${box.text}" has room to be read (${box.w} px)`).toBe(true);
      }
    });
  }
}

// T-1727: the fix is in the shell once (globals.css: the content box scrolls down only; ui.css: a template page clips
// sideways at phone width), so EVERY page, Desk, Options, Charts, System and Backtest included, holds still when the
// trader swipes sideways at 390 px. Old code: the content box was overflow:auto both ways, and only four pages had a
// clip rule of their own. A component's own sideways scroller that stays inside the screen (the KPI strip, a data
// table's scroll box, the Charts symbol rail on a phone) may pan; the page itself never does.
for (const p of PAGES) {
  test(`T-1727 ${p.name} at ${LAYOUT.viewports.phone.w} px: a sideways swipe never pans the page`, async ({page}) => {
    test.setTimeout(90_000);
    await page.setViewportSize({width: LAYOUT.viewports.phone.w, height: LAYOUT.viewports.phone.h});
    await page.clock.setFixedTime(new Date(p.when));
    await p.mock(page);
    await page.goto(p.path);
    await settle(page);
    const area = page.locator('[data-shell="app"] .app-content').first();
    const box = (await area.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + Math.min(box.height / 2, 300));
    await page.mouse.wheel(800, 0);
    await page.mouse.wheel(800, 0);
    const panned = await page.evaluate(() => {
      const vw = innerWidth;
      const PAGE = '.app-content, .content-wrap, .content-wrap > main, .content-wrap > div, .ui-page, .ui-content, .ui-main, .ui-grid';
      const out: string[] = [];
      if (scrollX !== 0) out.push(`the document is panned ${scrollX} px`);
      for (const el of document.querySelectorAll('[data-shell="app"] *')) {
        if (el.scrollLeft <= 0) continue;
        const r = el.getBoundingClientRect();
        // the page's own boxes never pan; a component scroller may, only while its box stays inside the screen
        if (el.matches(PAGE) || r.left < -1 || r.right > vw + 1) out.push(`${el.tagName.toLowerCase()}.${String(el.className).slice(0, 40)} panned ${el.scrollLeft} px`);
      }
      return out;
    });
    expect(panned, `${p.name}: nothing pans sideways`).toEqual([]);
  });
}
