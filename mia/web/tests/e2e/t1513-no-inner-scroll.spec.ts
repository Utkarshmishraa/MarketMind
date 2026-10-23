import path from 'node:path';
import {test, expect, type Page} from './support/test';
import type {Frame} from '@playwright/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {PAGES as NAV_PAGES, PAGE_TABS} from '../../components/shell/nav.js';
import {PAGES, MORE_VIEWS} from './support/sweep-pages';

// T-1513 RECURRING (owner 23 Oct 22:25: "no scroll rule on cards is still not followed"). The rule: a collapsed card never
// shows an inner scrollbar. When its content is larger than the space the grid can give, the card shows its top facts and
// the rest is one click away ("Show details" / "more": the drawer on the web, the card opened in place on the Desk). Only
// the cards declared as lists in mia/config/ui/layout.json (`listCards`) may scroll inside.
// The sweep: every page and view of the one navigation (components/shell/nav.js, so a new page is swept or this spec fails),
// and the Desk framed by the shell stand-in with every case of its SIMULATED fixture, at 1366x768 and 1673x908, fixed
// clock: zero elements inside a collapsed card (the card itself included) with overflow-y auto / scroll whose content is
// taller than its box (scrollHeight > clientHeight + 1), except declared list cards. Fails on develop b95eb529: Desk case
// cards (Levels, Risk, Evidence, Four questions, AI), Trades "How the money is counted", Options "<index> today" and
// "Charts, tables, other indices", the Dashboard heatmap, ... (counts in the T-1513 hand-back).
const SIZES = [[1366, 768], [1673, 908]] as const;
const LISTS: string[] = [...((LAYOUT as unknown as {listCards?: {ids?: string[]}}).listCards?.ids || [])];
const VIEWS = [...PAGES.filter(p => p.path !== '/orchestrator'), ...MORE_VIEWS];
const DESK_FIXTURE = path.resolve(__dirname, '../../../../tests/e2e/desk-fixture.cjs');

/** Every card on the page (web CardGrid cards and the Desk's case cards) and the scrolling boxes inside the collapsed ones. */
function innerScroll(lists: string[]) {
  const SEL = ['article.ui-card[data-card]', '.dv-casebody > .dv-flow > .dv-factcard', '.dv-casebody > .dv-flow > .dv-fcols > .dv-factcard',
    '.dv-casebody > .dv-side > *'].join(', ');
  const keyOf = (n: HTMLElement) => n.dataset.card || n.dataset.step || (n.classList.contains('dai') ? 'ai' : n.classList.contains('dv-eventscard') ? 'events'
    : n.classList.contains('dv-contextcard') ? 'context' : n.classList.contains('dv-score') ? 'score' : (n.querySelector('h3')?.textContent || n.className).trim().slice(0, 40));
  const out: string[] = [];
  const seen: string[] = [];
  const hidden: string[] = [];   // cards that cut content and offer no way to the rest ("Show details" / "more")
  let cut = 0;
  for (const card of Array.from(document.querySelectorAll<HTMLElement>(SEL))) {
    if (!card.getClientRects().length || card.classList.contains('dv-morecard')) continue;   // waiting behind "More (n)", or the More card
    if (card.dataset.open === '1') continue;   // a Desk card the trader opened in place (not collapsed)
    const key = keyOf(card);
    seen.push(key);
    if (lists.includes(key)) continue;
    let cuts = false;
    for (const el of [card, ...Array.from(card.querySelectorAll<HTMLElement>('*'))]) {
      if (!el.getClientRects().length) continue;
      const oy = getComputedStyle(el).overflowY;
      const over = el.scrollHeight > el.clientHeight + 1;
      if ((oy === 'auto' || oy === 'scroll') && over) {
        out.push(`${key}: <${el.tagName.toLowerCase()}${el.classList.length ? `.${el.classList[0]}` : ''}> ${el.scrollHeight}/${el.clientHeight} px`);
      }
      if (over && (el === card || el.matches('.ui-card-body, [data-noscroll]'))) cuts = true;
    }
    if (cuts) {
      cut += 1;
      const way = card.querySelector('[data-card-details], [data-card-more], .dv-cardopen');
      if (!way || !way.getClientRects().length) hidden.push(key);
    }
  }
  return {out, seen, hidden, cut};
}

/** Waits until no card box moved for 5 animation frames (the grid's measuring pass and re-pack are done); never a sleep. */
async function settleLayout(target: Page | Frame) {
  await target.evaluate(() => new Promise<void>((resolve) => {
    const sig = () => Array.from(document.querySelectorAll<HTMLElement>('article.ui-card, .dv-factcard, .dv-casebody > .dv-side > *'))
      .map((n) => { const r = n.getBoundingClientRect(); return `${Math.round(r.top)},${Math.round(r.left)},${Math.round(r.width)},${Math.round(r.height)},${n.scrollHeight}`; }).join('|');
    let last = sig(), still = 0, frames = 0;
    const step = () => {
      const now = sig();
      still = now === last ? still + 1 : 0; last = now; frames += 1;
      if (still >= 5 || frames > 600) resolve(); else requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }));
}

async function settlePage(page: Page) {
  await expect(page.locator('[data-shell="app"]')).toBeAttached({timeout: 40_000});
  await page.waitForLoadState('networkidle');
  const kpis = page.locator('.ui-kpis');
  if (await kpis.count()) await expect(kpis.first()).toHaveAttribute('data-kpi-ready', 'true', {timeout: 40_000});
  await settleLayout(page);
}

test('T-1513 the sweep covers every page and tab of the one navigation', () => {
  const swept = new Set([...VIEWS.map(v => v.path), '/orchestrator']);
  const nav = [...NAV_PAGES.map((p: {href: string}) => p.href), ...Object.values(PAGE_TABS as Record<string, {href: string}[]>).flat().map(t => t.href)];
  expect(nav.filter(href => !swept.has(href)), 'nav pages / tabs missing from support/sweep-pages.ts').toEqual([]);
});

for (const [w, h] of SIZES) {
  for (const v of VIEWS) {
    test(`T-1513 ${v.name} at ${w}x${h}: no collapsed card shows an inner scrollbar`, async ({page}) => {
      test.setTimeout(90_000);
      await page.setViewportSize({width: w, height: h});
      await page.clock.setFixedTime(new Date(v.when));
      await v.mock(page);
      await page.goto(v.path);
      await settlePage(page);
      const res = await page.evaluate(innerScroll, LISTS);
      console.log(`T-1513 ${v.name} ${w}x${h}: ${res.seen.length} cards, ${res.cut} cut, ${res.out.length} inner scrollbars ${res.out.join(' ; ')}`);
      if (process.env.T1513_SHOTS) await page.screenshot({path: path.join(process.env.T1513_SHOTS, `${v.name.replace(/[^a-z0-9]+/gi, '-')}-${w}.png`)});
      expect(res.out, `${v.name} at ${w}x${h}; cards: ${res.seen.join(' ')}`).toEqual([]);
      // the rest of a cut card is one click away
      expect(res.hidden, `${v.name} at ${w}x${h}: cards that cut content without "Show details" / "more"`).toEqual([]);
      const details = page.locator('.ui-grid article.ui-card [data-card-details]').first();
      if (await details.count()) {
        const id = await details.evaluate((b) => (b.closest('[data-card]') as HTMLElement).dataset.card);
        await details.click();
        await expect(page.locator('.ui-drawer[data-open="true"]'), '"Show details" opens the card in the drawer').toHaveAttribute('data-drawer', `card:${id}`);
      }
    });
  }

  // the Desk framed by the shell stand-in (as /orchestrator frames /orchestrator-ui), each case of the SIMULATED fixture
  test(`T-1513 Desk (framed) at ${w}x${h}: no collapsed case card shows an inner scrollbar, every case`, async ({page}) => {
    test.setTimeout(240_000);
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const {createServer, T0} = require(DESK_FIXTURE);
    const f = createServer();
    await new Promise<void>(r => f.server.listen(0, '127.0.0.1', () => r()));
    const base = `http://127.0.0.1:${f.server.address().port}`;
    try {
      await page.route(`${base}/**`, r => r.continue());   // the fixture is the Desk's backend (SIMULATED); the safety net stays for the rest
      await page.setViewportSize({width: w, height: h});
      await page.clock.setFixedTime(new Date(T0));
      await page.goto(`${base}/__shell`);
      const frame = (await (await page.waitForSelector('#f')).contentFrame())!;
      await frame.waitForSelector('.dv-row', {timeout: 30_000});
      await frame.waitForSelector('.ui-kpis[data-kpi-ready="true"]', {timeout: 15_000});
      const keys: string[] = await frame.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>('.dv-row[data-key]')).map(n => n.dataset.key as string));
      expect(keys.length, 'the fixture lists Desk rows').toBeGreaterThan(3);
      const found: string[] = [];
      let swept = 0;
      for (const key of keys) {
        const row = frame.locator(`.dv-row[data-key="${key}"]`).first();
        if (!(await row.isVisible())) continue;   // in a folded section
        await row.click();
        await frame.waitForFunction(k => (window as unknown as {MIA_DESK_V2: {state: {selected: string}}}).MIA_DESK_V2.state.selected === k, key, {timeout: 5000});
        await frame.waitForSelector('.dv-casebody', {timeout: 5000});
        await settleLayout(frame);
        const res = await frame.evaluate(innerScroll, LISTS);
        swept += 1;
        found.push(...res.out.map(o => `case ${key} › ${o}`));
        found.push(...res.hidden.map(k => `case ${key} › ${k}: cuts content without "Show details"`));
        if (process.env.T1513_SHOTS && swept <= 3) await page.screenshot({path: path.join(process.env.T1513_SHOTS, `desk-${key.replace(/[^a-z0-9]+/gi, '-')}-${w}.png`)});
      }
      console.log(`T-1513 Desk ${w}x${h}: ${swept} cases, ${found.length} inner scrollbars ${found.join(' ; ')}`);
      expect(swept, 'cases swept').toBeGreaterThan(3);
      expect(found, `Desk at ${w}x${h}`).toEqual([]);
      // "Show details" on a cut case card opens it in place, where it may scroll (an opened card is not collapsed)
      const firstCut = frame.locator('.dv-casebody [data-clipped="1"]').first();
      if (await firstCut.count()) {
        const cutCard = frame.locator(`.dv-casebody [data-card="${await firstCut.getAttribute('data-card')}"]`);
        await cutCard.locator(':scope > .dv-cardopen').click();
        await expect(cutCard).toHaveAttribute('data-open', '1');
        await expect(cutCard).toHaveAttribute('data-scroll', 'list');
      }
    } finally {
      f.server.close();
    }
  });
}
