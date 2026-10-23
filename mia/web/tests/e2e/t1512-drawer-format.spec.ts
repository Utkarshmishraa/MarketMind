import {test, expect, type Page} from './support/test';

// T-1512 (owner, 23 Oct 22:20: "data in the card details seems like a dump with no proper display format and plain text
// all across"): the web's KPI drawer and card drawers use the ONE card-detail formatter (lib/ui-core/fact-format.js,
// the Desk uses the same module). FIXTURE page /ui-fixture (no backend read), fixed clock, 1366x768, real clicks.
// FUNCTIONAL: a KPI's basis is label | value rows (change, why, what it is, source, as of), a card's '·' line reads as
// one sentence per line; no internal code, no '·' dump and no markdown symbol in a drawer. UX: values in the normal
// font with labels and values in two aligned columns. Fails on the old code: the KPI drawer printed
// "Source: fixture positions items · updated 12:02:47" as one line and a card drawer printed the card's '·' line.
const AT = Date.parse('2026-10-23T12:03:00+05:30');
const FORBIDDEN = /\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|\*\*|·/;

async function open(page: Page) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await page.goto('/ui-fixture');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
}
const rowsOf = (page: Page) => page.locator('.ui-drawer[data-open="true"] .ui-facts .ui-fact').evaluateAll(ns => ns.map(n => {
  const dt = n.querySelector('dt')!, dd = n.querySelector('dd')!;
  return {key: (n as HTMLElement).dataset.fact, label: dt.textContent, value: dd.textContent, font: getComputedStyle(dd).fontFamily,
    dtX: Math.round(dt.getBoundingClientRect().left), ddX: Math.round(dd.getBoundingClientRect().left)};
}));

test('T-1512 KPI drawer: the basis is label | value rows in words, aligned, in the normal font', async ({page}) => {
  await open(page);
  await page.locator('[data-kpi="open"]').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await expect(drawer.locator('.ui-facts')).toBeVisible();
  const rows = await rowsOf(page);
  const by = Object.fromEntries(rows.map(r => [r.key, r.value]));
  expect(by.change).toBe('1 at its stop');
  expect(by.help).toBe('Your open trades (FIXTURE)');
  expect(by.source).toBe('Fixture positions items');
  expect(by.asof).toMatch(/^12:02:\d\d$/);
  for (const r of rows) {
    expect(r.value, r.label!).not.toMatch(FORBIDDEN);
    expect(r.font, r.label!).not.toMatch(/Mono|monospace|Consolas/i);
  }
  expect(new Set(rows.map(r => r.dtX)).size).toBe(1);
  expect(new Set(rows.map(r => r.ddX)).size).toBe(1);
  await expect(drawer).not.toContainText('Source: fixture');
  await page.keyboard.press('Escape');
  // a KPI that is not available says why, in its own row
  await page.locator('[data-kpi="charges"]').click();
  const na = Object.fromEntries((await rowsOf(page)).map(r => [r.key, r.value]));
  expect(na.reason).toBe('Tracker not read since 12:01');
});

test("T-1512 card drawer: a card's '·' line reads as one sentence per line", async ({page}) => {
  await open(page);
  await page.locator('[data-card="events"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await expect(drawer.locator('.ui-factlist li')).toHaveText(['11:58 idea found', '12:02 entry reached']);
  const text = await drawer.locator('.ui-drawer-body').innerText();
  expect(text).not.toMatch(FORBIDDEN);
});
