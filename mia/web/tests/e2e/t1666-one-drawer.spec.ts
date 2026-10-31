import {test, expect, type Page} from './support/test';
import {PAGES, MORE_VIEWS} from './support/sweep-pages';
import {mockShell} from './support/shell-fixtures';
import {mockInsightContext} from './support/config-context';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';
import * as F from '../market-insight-fixtures.js';

// T-1666 (owner 24 Oct 09:42, screenshot of Options: the "5-minute option chart" drawer open and "Liquidity and cost"
// opened as a second drawer stacked over it; "model inside model - unable to read the data behind the model"). The rule,
// app-wide in the one drawer (components/ui/Drawer.tsx): only ONE drawer is ever in the DOM. A drawer opened from inside
// the open drawer replaces it and keeps a Back step ("‹ Back · Esc" and Esc return to it with its state); Esc on the
// first drawer closes it; a drawer opened from the page clears the stack. No dim over the page: it stays readable beside
// the drawer. SIMULATED backends, fixed clock, 1366x768.
// FUNCTIONAL: one `.ui-drawer` at most at every moment of the walk (a page-wide observer counts them), Back and Esc behave.
// UX: the page beside the drawer is not covered (no scrim), focus goes into the drawer and back to the opener.
// Fails on the old app: Options drew its chart drawers as a second overlay (own scrim, aria-modal) over the page's card
// drawer, the quick view and the Dashboard research drawer were second drawers too, and no drawer had a Back step.

/** Market insight · NIFTY (T-2449: the research page with the options tool first): SIMULATED Insight reads. */
async function mockOptions(page: Page) {
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
}

const DRAWER = '.ui-drawer';
const OPEN = '.ui-drawer[data-open="true"]';
// what opens another drawer from inside one (chart launchers, contract names, card titles of a nested grid)
const INNER = ['[data-drawer-launcher] button', '[data-quick-view="open"]', '[data-quick-view="name"]', 'button.ui-card-title'].map(s => `${OPEN} .ui-drawer-body ${s}`).join(', ');

/** Counts drawers and dimmed modal overlays on every DOM change from the first paint on (the most ever seen at once). */
async function watchDrawers(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as {__drawers: {max: number; modal: number}};
    w.__drawers = {max: 0, modal: 0};
    const count = () => {
      const n = document.querySelectorAll('.ui-drawer').length;
      const modal = [...document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"]')].filter(d => d.getClientRects().length).length;
      if (n > w.__drawers.max) w.__drawers.max = n;
      if (modal > w.__drawers.modal) w.__drawers.modal = modal;
    };
    new MutationObserver(count).observe(document, {subtree: true, childList: true, attributes: true, attributeFilter: ['data-open', 'class', 'hidden']});
  });
}
const seen = (page: Page) => page.evaluate(() => (window as unknown as {__drawers: {max: number; modal: number}}).__drawers);

async function settle(page: Page) {
  await expect(page.locator('[data-shell="app"]')).toBeAttached({timeout: 40_000});
  await page.waitForLoadState('networkidle');
  const kpis = page.locator('.ui-kpis');
  if (await kpis.count()) await expect(kpis.first()).toHaveAttribute('data-kpi-ready', 'true', {timeout: 40_000});
}

/** The page beside the open drawer is readable: the drawer takes one side and nothing dims or covers the rest. */
async function pageStaysReadable(page: Page) {
  const r = await page.evaluate(() => {
    const d = document.querySelector('.ui-drawer[data-open="true"]')!.getBoundingClientRect();
    const box = (document.querySelector('.app-content') || document.body).getBoundingClientRect();
    const x = Math.max(box.left + 4, d.left - 40), y = box.top + box.height / 2;
    const hit = document.elementFromPoint(x, y) as HTMLElement | null;
    return {drawerLeft: d.left, boxLeft: box.left, covered: Boolean(hit && hit.closest('[class*="crim"], [class*="backdrop"], .ui-drawer'))};
  });
  expect(r.drawerLeft - r.boxLeft, 'the drawer leaves the page visible beside it').toBeGreaterThan(100);
  expect(r.covered, 'no scrim or backdrop over the page beside the drawer').toBe(false);
}

/** From a drawer, open the first drawer link inside it; checks Back and Esc. Returns false when the drawer has none. */
async function nestedStep(page: Page, firstTitle: string) {
  const inner = page.locator(INNER).filter({visible: true}).first();
  if (!(await inner.count())) return false;
  await inner.click();
  await expect(page.locator(`${OPEN}[data-depth="2"]`), 'the inner drawer replaced the first one (one drawer, two deep)').toBeVisible();
  await expect(page.locator(DRAWER)).toHaveCount(1);
  const back = page.locator(`${OPEN} [data-drawer-back]`);
  await expect(back).toBeVisible();
  await expect(back).toBeFocused();
  await back.click();   // Back: the first drawer again, with its title
  await expect(page.locator(`${OPEN}[data-depth="1"] .ui-drawer-title`)).toHaveText(firstTitle);
  await expect(page.locator(`${OPEN} [data-drawer-back]`)).toHaveCount(0);
  await expect(page.locator(DRAWER)).toHaveCount(1);
  await inner.click();   // and Esc steps back too
  await expect(page.locator(`${OPEN}[data-depth="2"]`)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator(`${OPEN}[data-depth="1"] .ui-drawer-title`)).toHaveText(firstTitle);
  return true;
}

/** Opens card drawers in turn until one holds a drawer link; then the page-replaces-the-stack check; then Esc closes. */
async function walk(page: Page, name: string) {
  const titles = page.locator('article.ui-card[data-card] > header button.ui-card-title, .ui-kpi[data-kpi]:not([data-kpi-hidden])').filter({visible: true});
  const n = Math.min(await titles.count(), 10);
  let nested = false, opened = 0;
  for (let i = 0; i < n && !nested; i++) {
    const t = titles.nth(i);
    await t.click();
    const open = page.locator(OPEN);
    if (!(await open.count())) continue;   // a card that grows in place instead
    await expect(open).toBeVisible();
    await expect(page.locator(DRAWER), `${name}: one drawer`).toHaveCount(1);
    opened += 1;
    if (opened === 1) await pageStaysReadable(page);
    const title = (await open.locator('.ui-drawer-title').first().textContent()) || '';
    nested = await nestedStep(page, title);
    // from the page while a drawer is open (a title left of it, not under it): it replaces the drawer, no Back
    const left = await page.locator(OPEN).evaluate(d => d.getBoundingClientRect().left);
    const boxes = await titles.evaluateAll(ns => ns.map(el => el.getBoundingClientRect().right));
    const j = boxes.findIndex((right, k) => k !== i && right > 0 && right < left - 4);
    if (j >= 0) {
      await titles.nth(j).click();
      if (await page.locator(OPEN).count()) {
        await expect(page.locator(DRAWER), `${name}: a page click while a drawer is open keeps one drawer`).toHaveCount(1);
        await expect(page.locator(`${OPEN} [data-drawer-back]`), `${name}: opened from the page, so no Back`).toHaveCount(0);
      }
    }
    await page.keyboard.press('Escape');   // Esc on the first drawer closes it
    await expect(page.locator(OPEN)).toHaveCount(0);
  }
  return {opened, nested};
}

test.use({viewport: {width: 1366, height: 768}});

// pages whose drawers hold a drawer link (a chart launcher, a contract name): the nested step must run there
const MUST_NEST = new Set(['Options']);

for (const v of [...PAGES.filter(p => p.path !== '/orchestrator'), ...MORE_VIEWS]) {
  test(`T-1666 ${v.name}: one drawer at a time, Back and Esc`, async ({page}) => {
    test.setTimeout(120_000);
    await watchDrawers(page);
    await page.clock.setFixedTime(new Date(v.when));
    await v.mock(page);
    await page.goto(v.path);
    await settle(page);
    const res = await walk(page, v.name);
    console.log(`T-1666 ${v.name}: ${res.opened} drawers opened, nested step ${res.nested ? 'walked' : 'none (no drawer link inside)'}`);
    if (MUST_NEST.has(v.name)) expect(res.nested, `${v.name}: a drawer link inside a drawer was walked`).toBe(true);
    const s = await seen(page);
    expect(s.max, `${v.name}: drawers in the DOM at once`).toBeLessThanOrEqual(1);
    expect(s.modal, `${v.name}: dimmed modal dialogs`).toBe(0);
  });
}

test('T-1666 Options, the screenshot: 5-minute option chart and Easy to trade? (T-2507: was Liquidity and cost) are never two drawers; Back keeps the picked strike', async ({page}) => {
  test.setTimeout(120_000);
  await watchDrawers(page);
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await page.goto('/market-insight?symbol=NIFTY');
  await settle(page);
  const card = page.locator('article.ui-card[data-card="liquidity"]');
  // the order of the screenshot: the 5-minute option chart is open, then Easy to trade? is opened
  await page.getByTestId('mi-tools').locator('[data-drawer-launcher="optionChart"] button').click();
  await expect(page.locator(`${OPEN}[data-drawer="optionChart"]`)).toBeVisible();
  await expect(page.locator(`${OPEN} .ui-drawer-title`)).toHaveText('5-minute option chart');
  await pageStaysReadable(page);
  // from the page (the card sits beside / under the wide chart drawer; the keyboard reaches it): it replaces the chart,
  // never stacks over it
  await card.locator('button.ui-card-title').focus();
  await page.keyboard.press('Enter');
  await expect(page.locator(`${OPEN}[data-drawer="card:liquidity"]`)).toBeVisible();
  await expect(page.locator(DRAWER)).toHaveCount(1);
  await expect(page.locator(`${OPEN} [data-drawer-back]`)).toHaveCount(0);

  // inside Easy to trade?: pick a contract, scroll, open the 5-minute option chart from its drawer -> it stacks
  const liq = page.locator(OPEN);
  const pick = liq.locator('[data-viz="picker"] button').nth(1);
  await pick.click();
  await expect(pick).toHaveAttribute('aria-pressed', 'true');
  const body = liq.locator('.ui-drawer-body');
  const scrolled = await body.evaluate(el => { el.scrollTop = 120; return el.scrollTop; });
  await liq.locator('[data-drawer-launcher="optionChart"] button').click();
  await expect(page.locator(`${OPEN}[data-drawer="optionChart"][data-depth="2"]`)).toBeVisible();
  await expect(page.locator(DRAWER)).toHaveCount(1);
  await expect(page.locator(`${OPEN} [data-drawer-back]`)).toBeFocused();

  // Back: Easy to trade? again, the picked contract and the scroll kept
  await page.locator(`${OPEN} [data-drawer-back]`).click();
  await expect(page.locator(`${OPEN}[data-drawer="card:liquidity"][data-depth="1"]`)).toBeVisible();
  await expect(page.locator(OPEN).locator('[data-viz="picker"] button').nth(1)).toHaveAttribute('aria-pressed', 'true');
  await expect.poll(() => page.locator(`${OPEN} .ui-drawer-body`).evaluate(el => el.scrollTop)).toBe(scrolled);

  // Esc from the chart steps back; Esc on the first drawer closes it and focus returns to the card title
  await page.locator(OPEN).locator('[data-drawer-launcher="optionChart"] button').click();
  await expect(page.locator(`${OPEN}[data-depth="2"]`)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator(`${OPEN}[data-drawer="card:liquidity"]`)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator(OPEN)).toHaveCount(0);
  await expect(card.locator('button.ui-card-title')).toBeFocused();
  const s = await seen(page);
  expect(s.max).toBeLessThanOrEqual(1);
  expect(s.modal).toBe(0);
});

test('T-1666 Development: a ticket opens in the one drawer (no dimmed overlay); another ticket replaces it; Esc closes', async ({page}) => {
  test.setTimeout(90_000);
  const dev = MORE_VIEWS.find(v => v.path === '/development')!;
  await watchDrawers(page);
  await page.clock.setFixedTime(new Date(dev.when));
  await dev.mock(page);
  await page.goto('/development');
  await settle(page);
  await page.getByRole('tab', {name: 'All tickets'}).click();
  const tickets = page.getByRole('link', {name: /^Ticket /});
  await tickets.first().click();
  await expect(page.locator(`${OPEN}[data-drawer="dev-task"]`)).toBeVisible();
  await expect(page.locator(`${OPEN} [data-testid="dev-task"]`)).toContainText('ticket');
  await pageStaysReadable(page);
  const second = ((await tickets.nth(1).getAttribute('aria-label')) || '').replace(/^Ticket /, '');
  await tickets.nth(1).focus();   // from the page (the link sits under the drawer; the keyboard reaches it): it replaces it, no Back
  await page.keyboard.press('Enter');
  await expect(page.locator(`${OPEN} [data-testid="dev-task"]`)).toContainText(`ticket ${second}`);
  await expect(page.locator(DRAWER)).toHaveCount(1);
  await expect(page.locator(`${OPEN} [data-drawer-back]`)).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(page.locator(DRAWER)).toHaveCount(0);   // the shell draws no closed drawer
  const s = await seen(page);
  expect(s.max).toBeLessThanOrEqual(1);
  expect(s.modal).toBe(0);
});

test.describe('T-1666 React Desk', () => {
  let fx: DeskFixture;
  test.beforeAll(async () => { fx = await startDeskFixture(); });
  test.afterAll(async () => { await fx.close(); });
  test.afterEach(() => noFramedDeskPaths(fx));
  test.use({timezoneId: 'Asia/Kolkata'});

  test('T-1666 React Desk: help, KPIs and case cards share the one drawer', async ({page}) => {
    test.setTimeout(120_000);
    await watchDrawers(page);
    await openNew(page, fx);
    await readyNew(page);
    await page.locator('body').press('?');
    await expect(page.locator(`${OPEN} [data-testid="desk-help"]`)).toBeVisible();
    await expect(page.locator(DRAWER)).toHaveCount(1);
    await page.keyboard.press('Escape');
    await expect(page.locator(OPEN)).toHaveCount(0);
    const res = await walk(page, 'React Desk');
    expect(res.opened).toBeGreaterThan(0);
    const s = await seen(page);
    expect(s.max).toBeLessThanOrEqual(1);
    expect(s.modal).toBe(0);
  });
});
