// T-1943 (owner 26 Oct; live 29 Oct 03:20: every Dashboard drawer 489x732 even for 3 lines, 0 KPI tiles, "KITE_CLOSED",
// "as of UNAVAILABLE"). Behaviour: a drawer is as tall as its content (never the full page for a few tiles), at most the
// visible page area with its own scroll; the facts are KPI tiles; no raw code on screen. Mocked SIMULATED data, fixed clock.
import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {BRIEF_AT, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const brief = PREMARKET_PLAN.morning_brief;
const PLAN = {...PREMARKET_PLAN, morning_brief: {...brief,
  levels: {...brief.levels, above: {...brief.levels.above, trigger: {...brief.levels.above.trigger,
    as_of: 'UNAVAILABLE (session date 2026-10-07; close time not recorded)'},
  next: [{text: '25,300', label: 'OI resistance', source: 'KITE_CLOSED', as_of: BRIEF_AT, stale: false}]}}},
  session_plan: {bias: {value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: BRIEF_AT, stale: false}, today: null, history: []}};
const RAW = /KITE_CLOSED|as of UNAVAILABLE|Orchestrator|\b[A-Z]+_[A-Z_]+\b/;

async function openCard(page: Page, id: string) {
  await page.locator(`.ui-grid > [data-card="${id}"] .ui-card-title`).click();
  const drawer = page.locator(`aside.ui-drawer[data-open="true"][data-drawer="card:${id}"]`);
  await expect(drawer).toBeVisible();
  return drawer;
}
async function geometry(page: Page) {
  return page.locator('aside.ui-drawer[data-open="true"]').evaluate(el => {
    const r = el.getBoundingClientRect();
    const body = el.querySelector('.ui-drawer-body') as HTMLElement;
    const host = document.querySelector('#shell-content') || document.body;
    const area = host.getBoundingClientRect();
    return {top: r.top, bottom: r.bottom, height: r.height, viewport: innerHeight, areaBottom: Math.min(area.bottom, innerHeight),
      bodyScroll: body.scrollHeight, bodyClient: body.clientHeight, tiles: el.querySelectorAll('[data-ui="stat-tile"]').length};
  });
}

for (const size of [{width: 1366, height: 768}, {width: 384, height: 800}]) {
  test(`T-1943 drawers fit their content and show KPI tiles at ${size.width}x${size.height}`, async ({page}) => {
    await page.setViewportSize(size);
    await page.clock.setFixedTime(new Date('2026-10-08T09:10:00+05:30'));
    await mockBackends(page, undefined, PLAN as typeof PREMARKET_PLAN, BRIEF_AT);
    await page.goto(`${BASE_URL}/dashboard`);
    await expect(page.getByTestId('morning-brief')).toBeVisible();

    // the brief: many tiles; at most the visible page area, the body scrolls when they do not fit
    const big = await openCard(page, 'brief');
    await expect(big.getByTestId('brief-tiles').locator('[data-ui="stat-tile"]')).toHaveCount(9);
    await expect(big).not.toContainText(RAW);
    await expect(big).toContainText('Kite, last values at the close');
    await expect(big).toContainText('as of close of 7 Oct');
    const g = await geometry(page);
    expect(g.bottom).toBeLessThanOrEqual(g.viewport + 1);
    if (g.bodyScroll > g.bodyClient + 1) expect(g.bottom).toBeGreaterThan(g.areaBottom - 40);   // full only when it must scroll
    await page.keyboard.press('Escape');
    await expect(page.locator('aside.ui-drawer[data-open="true"]')).toHaveCount(0);

    // a small drawer (the NIFTY plan: one tile and no history) is far shorter than the page
    const plan = page.locator('.ui-grid > [data-card="niftyplan"]');
    if (await plan.count()) {
      const small = await openCard(page, 'niftyplan');
      await expect(small.locator('[data-ui="stat-tile"]')).toHaveCount(1);
      await expect(small).not.toContainText(RAW);
      const s = await geometry(page);
      expect(s.bodyScroll).toBeLessThanOrEqual(s.bodyClient + 1);   // nothing cut
      expect(s.height).toBeLessThan((g.areaBottom - g.top) * 0.6);
    }
  });
}
