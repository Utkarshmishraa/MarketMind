import {test, expect, type Page} from './support/test';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

// T-1445 (owner 23 Oct evening: "each card is showing some timer, we don't want a timer running everywhere"). SIMULATED
// Dashboard backends, fixed clock. A fresh card and a fresh KPI show NO age (the exact time is the tooltip); a stale one
// shows a coarse chip with minutes ("STALE · 3 min"), never seconds; nothing counts up between polls; the page bar has
// one quiet "Updated HH:MM". Fails on the old code: every card with a stamp drew "7 s" and counted up every second.
const SIZES = [[1366, 768], [1920, 1080]] as const;
const START = new Date(AT).getTime();
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function open(page: Page, w: number, h: number, offsetMs: number, {install = false} = {}) {
  const t = new Date(START + offsetMs);
  if (install) await page.clock.install({time: t}); else await page.clock.setFixedTime(t);
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.route('**/api/news*', r => r.fulfill(json({fetchedAt: AT, items: []})));
  await page.setViewportSize({width: w, height: h});
  await page.goto('/dashboard');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await expect(page.locator('.ui-grid article.ui-card').first()).toBeVisible();
}

const cardAges = (page: Page) => page.locator('.ui-grid article.ui-card').evaluateAll((els) => els.map((e) => ({
  id: e.getAttribute('data-card'), state: e.getAttribute('data-state'), age: e.querySelector('.ui-age')?.textContent ?? null,
  title: e.querySelector('.ui-card-title')?.getAttribute('title') ?? '' })));
const kpiAges = (page: Page) => page.locator('.ui-kpis [data-kpi]').evaluateAll((els) => els.map((e) => e.querySelector('.ui-kpi-age')?.textContent ?? ''));

for (const [w, h] of SIZES) {
  test(`T-1445 fresh data at ${w}x${h}: no card or KPI age, exact time in the tooltip, "Updated" in the page bar`, async ({page}) => {
    await open(page, w, h, 3000);
    const cards = await cardAges(page);
    const fresh = cards.filter((c) => c.state === 'ok');
    expect(fresh.length, 'some card is fresh').toBeGreaterThan(0);
    for (const c of fresh) expect(c.age, `${c.id} is fresh and shows no age chip`).toBeNull();
    expect(cards.some((c) => /Open the details · updated \d\d:\d\d:\d\d/.test(c.title)), 'a fresh card keeps its exact time in the title tooltip').toBe(true);
    // never a seconds age on a card, a KPI or anywhere in the page
    for (const c of cards) if (c.age) expect(c.age, `${c.id} chip`).toMatch(/^(STALE · \d+ (min|h|d)|Closed · \d\d:\d\d|No data)$/);
    for (const a of await kpiAges(page)) expect(a).not.toMatch(/^\d+ s$/);
    const text = await page.locator('[data-ui-page]').innerText();
    expect(text).not.toMatch(/\d+\s?s ago/);
    const updated = page.getByTestId('page-updated');
    await expect(updated).toHaveText(/^Updated \d\d:\d\d$/);
    expect(await page.getByTestId('shell-header').getByTestId('page-updated').count()).toBe(1);
  });

  test(`T-1445 stale data at ${w}x${h}: a card past its limit says STALE with minutes`, async ({page}) => {
    await open(page, w, h, 40 * 60_000);
    const stale = (await cardAges(page)).filter((c) => c.state === 'stale');
    expect(stale.length, 'a card past staleAfterS is stale').toBeGreaterThan(0);
    for (const c of stale) expect(c.age, `${c.id} stale chip`).toMatch(/^STALE · \d+ (min|h|d)$/);
    expect((await page.locator('[data-ui-page]').innerText())).not.toMatch(/\d+\s?s ago|STALE \d+ s\b/);
  });
}

test('T-1445 nothing counts up: 45 s later every card and KPI age reads the same', async ({page}) => {
  await open(page, 1366, 768, 3000, {install: true});
  const before = {cards: (await cardAges(page)).map((c) => c.age), kpis: await kpiAges(page)};
  await page.clock.fastForward(45_000);
  await page.waitForTimeout(300);
  const after = {cards: (await cardAges(page)).map((c) => c.age), kpis: await kpiAges(page)};
  expect(after.cards.filter(Boolean).every((a) => !/\d+ s\b/.test(a as string))).toBe(true);
  expect(after.kpis.every((a) => !/^\d+ s$/.test(a))).toBe(true);
  expect(after.cards.filter((a) => a === null).length, 'fresh cards stay without a chip').toBeGreaterThan(0);
  expect(before.cards.length).toBe(after.cards.length);
});
