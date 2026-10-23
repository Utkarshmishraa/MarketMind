import fs from 'node:fs';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';

// T-1398 (T-1394 section 5, B3): the web components (components/ui: KpiStrip, CardGrid, Drawer) and the Desk's vanilla
// twins (mia/orchestrator/dashboard/ui-kpi.js, ui-grid.js, ui-drawer.js) render the SAME fixture (app/ui-fixture/fixture.js)
// with the same boxes and styles within 1 px, and behave the same (KPIs shown, card placement, More, drawer). The web side
// is the /ui-fixture page inside the app shell; the Desk side is a harness page on a fake origin that loads the Desk's own
// files from disk, exactly as the Orchestrator serves them (/ui-tokens.css, /ui-core/*, /ui-layout.js, /ui-*.js). FIXTURE
// data only, fixed clock. Fails on the old behaviour: before B3 the Desk had no ui-*.js modules (the harness renders nothing).

const REPO = path.resolve(__dirname, '../../../..');
const DESK = 'http://desk.fixture';
const AT = new Date('2026-10-23T12:03:00+05:30');
const FILES: Record<string, [string, string]> = {
  '/': [path.join(__dirname, 'support/ui-parity-desk.html'), 'text/html'],
  '/fixture.js': [path.join(REPO, 'mia/web/app/ui-fixture/fixture.js'), 'text/javascript'],
  '/ui-layout.js': [path.join(REPO, 'mia/web/lib/ui-layout.js'), 'text/javascript'],
  '/ui-tokens.css': [path.join(REPO, 'mia/orchestrator/dashboard/ui-tokens.css'), 'text/css'],
};

async function openDesk(page: Page, w: number, h: number) {
  await page.route(`${DESK}/**`, async route => {
    const p = new URL(route.request().url()).pathname;
    const core = /^\/ui-core\/([a-z][a-z0-9-]*\.(js|css))$/.exec(p);
    const comp = /^\/(ui-[a-z]+\.js)$/.exec(p);
    const hit = FILES[p] || (core ? [path.join(REPO, 'mia/web/lib/ui-core', core[1]), core[2] === 'css' ? 'text/css' : 'text/javascript']
      : comp ? [path.join(REPO, 'mia/orchestrator/dashboard', comp[1]), 'text/javascript'] : null);
    if (!hit || !fs.existsSync(hit[0])) return route.fulfill({status: 404, body: 'not found'});
    return route.fulfill({status: 200, contentType: hit[1], body: fs.readFileSync(hit[0])});
  });
  await page.goto(`${DESK}/?w=${w}&h=${h}`);
  await expect(page.locator('body[data-ready="true"]')).toHaveCount(1);
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toHaveCount(1);
}

// boxes relative to the .ui-page origin, and the styles the eye compares, per component
async function measure(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('.ui-page')!.getBoundingClientRect();
    const STYLE = ['paddingTop', 'paddingLeft', 'fontSize', 'fontWeight', 'lineHeight', 'color', 'backgroundColor', 'borderTopColor',
      'borderLeftColor', 'borderLeftWidth', 'borderRadius'] as const;
    const read = (el: Element | null) => {
      if (!el) return null;
      const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
      return {x: r.left - root.left, y: r.top - root.top, w: r.width, h: r.height,
        style: Object.fromEntries(STYLE.map(k => [k, cs[k]])), text: (el.textContent || '').trim()};
    };
    const out: Record<string, ReturnType<typeof read>> = {page: {...read(document.querySelector('.ui-page'))!, x: 0, y: 0},
      kpis: read(document.querySelector('.ui-kpis')), grid: read(document.querySelector('.ui-grid'))};
    document.querySelectorAll('.ui-kpi').forEach(k => {
      const id = k.getAttribute('data-kpi');
      out[`kpi:${id}`] = read(k);
      for (const part of ['ui-kpi-label', 'ui-kpi-age', 'ui-kpi-value', 'ui-kpi-change']) out[`kpi:${id}:${part}`] = read(k.querySelector(`.${part}`));
    });
    document.querySelectorAll('.ui-grid > [data-card]').forEach(c => {
      const id = c.getAttribute('data-card');
      out[`card:${id}`] = read(c);
      for (const part of ['ui-card-title', 'ui-card-body', 'ui-age', 'ui-chip', 'ui-btn', 'ui-state']) out[`card:${id}:${part}`] = read(c.querySelector(`.${part}`));
    });
    const facts = {
      kpiVisible: document.querySelector('.ui-kpis')!.getAttribute('data-kpi-visible'),
      kpiCount: document.querySelector('.ui-kpis')!.getAttribute('data-kpi-count'),
      hidden: [...document.querySelectorAll('.ui-kpi[data-kpi-hidden="true"]')].map(k => k.getAttribute('data-kpi')),
      states: [...document.querySelectorAll('.ui-kpi')].map(k => `${k.getAttribute('data-kpi')}:${k.getAttribute('data-state')}:${k.getAttribute('data-age')}`),
      cols: document.querySelector('.ui-grid')!.getAttribute('data-grid-cols'),
      cards: [...document.querySelectorAll<HTMLElement>('.ui-grid > [data-card]')].map(c => `${c.dataset.card} r${c.style.gridRow} c${c.style.gridColumn} ${c.dataset.state || ''}`),
      more: document.querySelector('[data-card="more"]')?.getAttribute('data-more-count') ?? null,
    };
    return {boxes: out, facts};
  });
}

function compare(web: Awaited<ReturnType<typeof measure>>, desk: Awaited<ReturnType<typeof measure>>) {
  const diffs: string[] = [];
  for (const [key, a] of Object.entries(web.boxes)) {
    const b = desk.boxes[key];
    if (!a || !b) { if (a || b) diffs.push(`${key}: present on ${a ? 'web' : 'Desk'} only`); continue; }
    for (const k of ['x', 'y', 'w', 'h'] as const) if (Math.abs(a[k] - b[k]) > 1) diffs.push(`${key}.${k}: web ${a[k].toFixed(1)} Desk ${b[k].toFixed(1)}`);
    for (const [k, v] of Object.entries(a.style)) {
      const px = /^(-?[\d.]+)px$/.exec(String(v)), py = /^(-?[\d.]+)px$/.exec(String(b.style[k]));
      if (px && py ? Math.abs(Number(px[1]) - Number(py[1])) > 1 : v !== b.style[k]) diffs.push(`${key}.${k}: web ${v} Desk ${b.style[k]}`);
    }
    if (a.text !== b.text) diffs.push(`${key}.text: web "${a.text}" Desk "${b.text}"`);
  }
  for (const key of Object.keys(desk.boxes)) if (!(key in web.boxes)) diffs.push(`${key}: present on Desk only`);
  return diffs;
}

for (const [name, vp] of Object.entries({laptop: LAYOUT.viewports.laptop, desktop: LAYOUT.viewports.desktop})) {
  test(`T-1398 web and Desk layout components match within 1 px at ${vp.w}x${vp.h} (${name})`, async ({page, context}) => {
    await page.setViewportSize({width: vp.w, height: vp.h});
    await page.clock.setFixedTime(AT);
    await page.goto('/ui-fixture');
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toHaveCount(1, {timeout: 30_000});
    await expect(page.locator('.ui-grid > [data-card]').first()).toBeVisible();
    const web = await measure(page);

    const desk = await context.newPage();
    await desk.setViewportSize({width: vp.w, height: vp.h});
    await desk.clock.setFixedTime(AT);
    await openDesk(desk, web.boxes.page!.w, web.boxes.page!.h);
    const deskM = await measure(desk);

    // behaviour first (readable failures), then every box and style
    expect(deskM.facts, 'same KPIs shown and hidden, same states, same card placement and More count').toEqual(web.facts);
    expect(Number(web.facts.kpiVisible)).toBe(vp.w >= 1600 ? LAYOUT.bp['1600'].kpis : LAYOUT.bp['1366'].kpis);
    expect(compare(web, deskM), 'every component box and style within 1 px').toEqual([]);

    // the drawer: a KPI click opens it with the KPI's basis, Esc closes it and focus returns to the KPI, on both
    const drawers = [];
    for (const p of [page, desk]) {
      await p.locator('.ui-kpi[data-kpi="net"]').click();
      const d = p.locator('.ui-drawer[data-open="true"]');
      await expect(d).toHaveAttribute('data-drawer', 'kpi:net');
      await expect(d.locator('[data-drawer-close]')).toBeFocused();
      drawers.push(await p.evaluate(() => {
        const root = document.querySelector('.ui-page')!.getBoundingClientRect();
        const r = document.querySelector('.ui-drawer')!.getBoundingClientRect();
        return {x: r.left - root.left, w: r.width, h: r.height, title: document.querySelector('.ui-drawer-title')!.textContent,
          body: document.querySelector('.ui-drawer-body')!.textContent};
      }));
      await p.keyboard.press('Escape');
      await expect(p.locator('.ui-drawer[data-open="false"]')).toHaveCount(1);
      await expect(p.locator('.ui-kpi[data-kpi="net"]')).toBeFocused();
    }
    expect(Math.abs(drawers[0].x - drawers[1].x), 'drawer x').toBeLessThanOrEqual(1);
    expect(Math.abs(drawers[0].w - drawers[1].w), 'drawer width').toBeLessThanOrEqual(1);
    expect(drawers[1].title).toBe(drawers[0].title);
    expect(drawers[1].body).toBe(drawers[0].body);

    // the More card opens the drawer listing the cards that did not fit, on both
    for (const p of [page, desk]) {
      await p.locator('[data-card="more"]').click();
      await expect(p.locator('.ui-drawer[data-open="true"]')).toHaveAttribute('data-drawer', 'card:more');
      await expect(p.locator('.ui-drawer [data-more-item]')).toHaveCount(Number(web.facts.more));
      await p.keyboard.press('Escape');
    }
    await desk.close();
  });
}
