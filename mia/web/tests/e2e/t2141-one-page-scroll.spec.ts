import {test, expect, type Page} from './support/test';
import {settle} from './support/visible-text';
import {PAGES} from './support/sweep-pages';

// T-2141 (owner 29 Oct 2026: "vertical and horizontal scroll bars are visible all across the application"; the standard
// dashboard app shell): the document never scrolls; ONE main content container (.content-wrap) is the page's only
// vertical scroll area and reaches the page's last box; no page layout box scrolls on its own (old code: the legacy
// `.viewport-layout .content-wrap { overflow:hidden }` outranked the shell's scroller, so pages scrolled inside their
// own main, section panel or Desk list: Desk lists 803 of 1677 px); nothing is wider than the screen. Only bounded areas
// may scroll inside: a chart canvas, a table's own box, the alerts rail, the drawer, a menu, and the header / nav /
// KPI strip sideways. SIMULATED data, fixed clock, at 384, 768, 1366 and 1920 px.
const SIZES = [{w: 384, h: 800}, {w: 768, h: 1024}, {w: 1366, h: 768}, {w: 1920, h: 1080}];
// Reasoned exception for the owner to review: the Charts page's side cards (components/chart, owned by the Charts agent
// in this round, 29 Oct) still scroll inside their own box; the Charts layout change moves them onto the page scroll.
const OWNED_ELSEWHERE = '[class*="LiveChart_card"]';

async function scrollFacts(page: Page) {
  return page.evaluate((owned) => {
    const vw = innerWidth;
    const main = document.querySelector<HTMLElement>('.content-wrap')!;
    // bounded areas that may scroll inside (their own box), never the page layout
    const allowed = (el: Element) => el === main || Boolean(el.closest('.ui-drawer, [data-testid="alert-box"], [role="dialog"], [role="menu"], header, nav, .ui-kpis'))
      || Boolean(el.querySelector(':scope table, :scope canvas')) || el.matches('table, canvas, textarea, select, pre, code') || el.matches(owned);
    const name = (el: Element) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''}${el.getAttribute('data-testid') ? `[data-testid=${el.getAttribute('data-testid')}]` : ''}${el.getAttribute('data-card') ? `[data-card=${el.getAttribute('data-card')}]` : ''}.${String(el.className).slice(0, 60)}`;
    const vertical: string[] = [], sideways: string[] = [];
    for (const el of document.querySelectorAll<HTMLElement>('[data-shell="app"] *')) {
      if (el.getClientRects().length === 0) continue;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || el.closest('.ui-drawer:not([data-open="true"])')) continue;
      if (/(auto|scroll)/.test(cs.overflowY) && el.scrollHeight > el.clientHeight + 1 && !allowed(el)) vertical.push(`${name(el)} scrolls ${el.scrollHeight} px in ${el.clientHeight} px`);
      if (/(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1 && !allowed(el)) sideways.push(`${name(el)} scrolls sideways ${el.scrollWidth} px in ${el.clientWidth} px`);
    }
    // the main container reaches its last box: scrolled to the end, the last laid-out box of the page is inside it
    main.scrollTop = main.scrollHeight;
    // a box inside a bounded area (its own scroll or clip box: a chart pane, a table) is reached by that area, not the page
    const reachable = (e: HTMLElement) => { for (let a = e.parentElement; a && a !== main; a = a.parentElement) if (getComputedStyle(a).overflowY !== 'visible') return false; return true; };
    const boxes = [...main.querySelectorAll<HTMLElement>('.ui-card, section, article, [data-testid]')].filter(e => e.getClientRects().length && !e.closest('.ui-drawer') && reachable(e));
    const bottom = Math.max(0, ...boxes.map(e => e.getBoundingClientRect().bottom));
    const reach = bottom - main.getBoundingClientRect().bottom;
    const doc = document.scrollingElement!;
    doc.scrollTop = 10_000;   // the document itself never scrolls
    // what makes the main container wider than itself (named in the failure)
    const mb = main.getBoundingClientRect();
    const wide = main.scrollWidth - main.clientWidth > 1 ? [...main.querySelectorAll<HTMLElement>('*')].filter(e => e.getClientRects().length && (e.getBoundingClientRect().right > mb.right + 1
      || (e.children.length === 0 && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX === 'visible'))
      && !e.closest('.ui-drawer:not([data-open="true"])') && (() => { for (let x = e.parentElement; x && x !== main; x = x.parentElement) if (getComputedStyle(x).overflowX !== 'visible') return false; return true; })()).slice(0, 8).map(e => `${name(e)} right ${Math.round(e.getBoundingClientRect().right)} (content ${e.scrollWidth} in ${e.clientWidth}) > ${Math.round(mb.right)}`) : [];
    return {vw, docW: doc.scrollWidth, scrollY: window.scrollY, mainW: main.scrollWidth - main.clientWidth, wide, reach, vertical: [...new Set(vertical)].slice(0, 12), sideways: [...new Set(sideways)].slice(0, 12)};
  }, OWNED_ELSEWHERE);
}

for (const size of SIZES) {
  for (const p of PAGES) {
    test(`T-2141 ${p.name} at ${size.w}x${size.h}: one page scroll, nothing sideways`, async ({page}) => {
      test.setTimeout(90_000);
      await page.setViewportSize({width: size.w, height: size.h});
      await page.clock.setFixedTime(new Date(p.when));
      await p.mock(page);
      await page.goto(p.path);
      await settle(page);
      const m = await scrollFacts(page);
      expect(m.scrollY, `${p.name}: the document never scrolls`).toBe(0);
      expect(m.docW, `${p.name}: the document is no wider than the screen`).toBeLessThanOrEqual(m.vw);
      expect(m.mainW, `${p.name}: the main container never scrolls sideways (${m.wide.join('; ')})`).toBeLessThanOrEqual(1);
      expect(m.reach, `${p.name}: scrolled to the end, the page's last box is inside the main container`).toBeLessThanOrEqual(2);
      expect(m.vertical, `${p.name}: no other vertical scroll area in the page layout`).toEqual([]);
      expect(m.sideways, `${p.name}: no box scrolls sideways outside a table, chart, menu or the KPI strip`).toEqual([]);
    });
  }
}
