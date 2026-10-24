import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {boxOf, expectInside} from './support/layout-relations';

// T-1398 (T-1394 section 3, owner 22 Oct "freeze it and start building"): the one-layout components on the FIXTURE page
// /ui-fixture (no backend read; the shell's own reads get the safety net's 503). Behaviour and trader needs, never
// pixels: the layout numbers come from mia/config/ui/layout.json (LAYOUT). Fails on the old code: /ui-fixture and the
// components did not exist. FUNCTIONAL: every KPI has a value or a reason, ages, states, More, the drawer. UX: nothing
// cut off, nothing overlaps, no page scroll, no layout shift, 12 px minimum text, the drawer opens fast and closes on Esc.
const AT = Date.parse('2026-10-23T12:03:00+05:30');   // a session time; the fixture's ages are relative to the page clock

async function open(page: Page, w: number, h: number, query = '') {
  await page.setViewportSize({width: w, height: h});
  await page.clock.setFixedTime(new Date(AT));
  await page.addInitScript(() => {
    (window as any).__cls = 0;
    new PerformanceObserver(list => { for (const e of list.getEntries() as any[]) if (!e.hadRecentInput) (window as any).__cls += e.value; })
      .observe({type: 'layout-shift', buffered: true});
  });
  await page.goto(`/ui-fixture${query}`);
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
  await expect(page.locator('.ui-grid .ui-card').first()).toBeVisible();
}

const sizes = [[LAYOUT.viewports.laptop.w, LAYOUT.viewports.laptop.h, '1366'], [LAYOUT.viewports.desktop.w, LAYOUT.viewports.desktop.h, '1920']] as const;

for (const [w, h, bp] of sizes) {
  test(`T-1398 KPI strip and card grid follow the layout config at ${w}x${h}`, async ({page}) => {
    await open(page, w, h);
    const facts = await page.evaluate(() => {
      const strip = document.querySelector('.ui-kpis') as HTMLElement;
      const sb = strip.getBoundingClientRect();
      const kpis = [...strip.querySelectorAll<HTMLElement>('.ui-kpi')].map(k => {
        const b = k.getBoundingClientRect();
        const v = k.querySelector<HTMLElement>('.ui-kpi-value')!, c = k.querySelector<HTMLElement>('.ui-kpi-change')!;
        return {id: k.dataset.kpi, shown: b.top >= sb.top - 1 && b.bottom <= sb.bottom + 1, hidden: k.dataset.kpiHidden === 'true',
          value: v.textContent, age: k.querySelector('.ui-kpi-age')!.textContent, state: k.dataset.state, ageState: k.dataset.age,
          cut: v.scrollWidth > v.clientWidth + 1 || c.scrollWidth > c.clientWidth + 1};
      });
      const grid = document.querySelector('.ui-grid') as HTMLElement;
      const gb = grid.getBoundingClientRect();
      const cards = [...grid.children].map(el => { const b = el.getBoundingClientRect(); return {id: (el as HTMLElement).dataset.card, x: b.left, y: b.top, r: b.right, btm: b.bottom}; });
      const rows = getComputedStyle(grid).gridTemplateRows.split(' ').filter(Boolean).map(parseFloat);
      const cols = getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length;
      const overlap = cards.some((a, i) => cards.some((b, j) => i < j && a.x < b.r - 1 && b.x < a.r - 1 && a.y < b.btm - 1 && b.y < a.btm - 1));
      const outside = cards.filter(c => c.x < gb.left - 1 || c.r > gb.right + 1 || c.y < gb.top - 1 || c.btm > gb.bottom + 1).map(c => c.id);
      // every grid cell is covered by a card (no blank slot)
      let covered = 0;
      const span = (v: string) => Number((/span (\d+)/.exec(v) || [0, 1])[1]);
      for (const el of grid.children as any) covered += span(el.style.gridRow) * span(el.style.gridColumn);
      const page = document.querySelector('.ui-page') as HTMLElement;
      const small = [...page.querySelectorAll<HTMLElement>('*')].filter(e => e.childNodes.length && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent!.trim())
        && parseFloat(getComputedStyle(e).fontSize) < 12).map(e => e.textContent);
      const scroller = document.scrollingElement!;
      return {kpis, cards, rows, cols, overlap, outside, covered, small, more: grid.querySelector<HTMLElement>('[data-card="more"]')?.dataset.moreCount,
        pageScroll: scroller.scrollHeight > innerHeight + 1, pageFits: page.getBoundingClientRect().bottom <= innerHeight + 1};
    });
    const shown = LAYOUT.bp[bp].kpis;
    expect(facts.kpis.filter(k => k.shown).length, 'KPIs on screen = layout bp kpis').toBe(shown);
    expect(facts.kpis.filter(k => k.hidden).map(k => k.id), 'the KPIs the screen hides are inert').toEqual(facts.kpis.slice(shown).map(k => k.id));
    for (const k of facts.kpis.filter(x => x.shown)) {
      expect(k.value, `${k.id} has a value or says why`).toBeTruthy();
      expect(k.cut, `${k.id} value and change are not cut off`).toBe(false);
    }
    const byId = Object.fromEntries(facts.kpis.map(k => [k.id, k]));
    expect(byId.open.age, 'T-1445: a fresh number shows no ticking age (was "13 s"); stale ones say so below').toBe('');
    expect(byId.gap.ageState).toBe('stale');
    expect(byId.gap.age, 'over the stale limit the age says STALE').toMatch(/^STALE /);
    expect(byId.charges.value).toBe('Not available');
    expect(byId.net.state, 'money against you is red by the rule').toBe('crit');
    expect(facts.rows.length, 'the grid has LAYOUT.rows rows').toBe(LAYOUT.rows);
    expect(Math.max(...facts.rows) - Math.min(...facts.rows), 'rows are equal').toBeLessThanOrEqual(1);
    expect(facts.cols, 'columns from the layout breakpoint').toBe(LAYOUT.bp[bp].cols.full);
    expect(facts.cards.length, 'at most maxCards cards').toBeLessThanOrEqual(LAYOUT.maxCards);
    expect(Number(facts.more), 'the rest is behind More (n)').toBe(12 - (facts.cards.length - 1));
    expect(facts.covered, 'no blank slot').toBe(facts.cols * LAYOUT.rows);
    expect(facts.overlap, 'no card overlaps another').toBe(false);
    expect(facts.outside, 'no card leaves the grid').toEqual([]);
    expect(facts.small, 'no text under 12 px').toEqual([]);
    expect(facts.pageFits && !facts.pageScroll, 'nothing scrolls the page').toBe(true);
    await page.waitForTimeout(0);
    expect(await page.evaluate(() => (window as any).__cls), 'no layout shift').toBeLessThanOrEqual(0.001);
  });
}

test('T-1398 card states: stale greys and says STALE, not available says why with the last good time', async ({page}) => {
  await open(page, 1366, 768);
  const mkt = page.locator('[data-card="mkt"]');
  await expect(mkt).toHaveAttribute('data-state', 'stale');
  await expect(mkt.locator('.ui-age')).toHaveText(/^STALE · 6 min$/);   // T-1445: coarse words, no seconds
  const na = page.locator('[data-card="tracker"]');
  await expect(na).toHaveAttribute('data-state', 'na');
  await expect(na).toContainText('Not available: Tracker not read since 12:01 · last good 12:01');
});

test('T-1398 drawer: a KPI, a card title and More open it; Esc and Close close it; focus returns', async ({page}) => {
  await open(page, 1366, 768);
  const drawer = page.locator('.ui-drawer');
  await expect(drawer).toHaveAttribute('data-open', 'false');
  const kpi = page.locator('[data-kpi="open"]');
  await kpi.click();
  await expect(drawer).toHaveAttribute('data-open', 'true');
  await expect(drawer.locator('.ui-drawer-title')).toHaveText('Open trades');
  await expect(drawer.locator('[data-fact="source"] dd')).toHaveText('Fixture positions items');   // T-1512: a fact row
  await expect(drawer.locator('[data-drawer-close]')).toBeFocused();
  // the drawer sits over the content, never over the shell header or rail, and takes drawerPct of the page area
  const [db, pb] = [await boxOf(drawer, 'drawer'), await boxOf(page.locator('.ui-page'), 'page area')];
  expect(Math.abs(db.width - pb.width * LAYOUT.drawerPct / 100)).toBeLessThanOrEqual(2);   // the one config value
  await expectInside(db, pb, 'the drawer ends inside the page area', 'x');
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveAttribute('data-open', 'false');
  await expect(kpi).toBeFocused();
  // the 6th KPI, hidden at 1366, is one click away in the drawer of the 5th
  await page.locator('[data-kpi="charges"]').click();
  await expect(drawer.locator('[data-kpi-extra="done"]')).toContainText('Done today');
  await drawer.locator('[data-drawer-close]').click();
  await expect(drawer).toHaveAttribute('data-open', 'false');
  await page.locator('[data-card="past"] .ui-card-title').click();
  await expect(drawer.locator('.ui-drawer-title')).toHaveText('Past results');
  await page.keyboard.press('Escape');
  const more = page.locator('[data-card="more"]');
  await more.click();
  await expect(drawer.locator('[data-more-item]')).toHaveCount(Number(await more.getAttribute('data-more-count')));
});

test('T-1398 "more" grows a card one row only into a free cell, else opens the drawer', async ({page}) => {
  await open(page, 1366, 768);
  const money = page.locator('[data-card="money"]');
  const rows = Number(await money.getAttribute('data-rows'));
  const btn = money.locator('[data-card-more]');
  if (await btn.count()) {
    await btn.click();
    const grown = Number(await money.getAttribute('data-rows'));
    if (grown === rows) await expect(page.locator('.ui-drawer')).toHaveAttribute('data-open', 'true');
    else { expect(grown).toBe(rows + 1); await expect(money).toContainText('Target 2 82.05'); }
  } else {
    await expect(money, 'a card that already has room shows its full detail').toContainText('Target 2 82.05');
  }
  const scroller = await page.evaluate(() => document.scrollingElement!.scrollHeight <= innerHeight + 1);
  expect(scroller, 'growing never scrolls the page').toBe(true);
});

test('T-1398 with a list column the grid uses the list column count and the list keeps its width', async ({page}) => {
  await open(page, 1366, 768, '?list=1');
  const cols = await page.locator('.ui-grid').evaluate(g => getComputedStyle(g).gridTemplateColumns.split(' ').length);
  expect(cols).toBe(LAYOUT.bp['1366'].cols.list);
  const list = await page.locator('.ui-list').boundingBox();
  expect(Math.abs(list!.width - LAYOUT.bp['1366'].list)).toBeLessThanOrEqual(1);
});

test('T-1398 phone: KPIs scroll sideways at the phone width, cards stack', async ({page}) => {
  await open(page, LAYOUT.viewports.phone.w, LAYOUT.viewports.phone.h);
  const f = await page.evaluate(() => {
    const strip = document.querySelector('.ui-kpis') as HTMLElement;
    const k = strip.querySelector('.ui-kpi') as HTMLElement;
    return {scrolls: strip.scrollWidth > strip.clientWidth, kpiW: k.getBoundingClientRect().width,
      stacked: getComputedStyle(document.querySelector('.ui-grid')!).display, all: strip.querySelectorAll('.ui-kpi:not([data-kpi-hidden])').length};
  });
  expect(f.scrolls).toBe(true);
  expect(Math.abs(f.kpiW - LAYOUT.bp.phone.kpiWidth)).toBeLessThanOrEqual(1);
  expect(f.all, 'the phone shows every KPI in the sideways row').toBe(6);
  expect(f.stacked).toBe('flex');
});
