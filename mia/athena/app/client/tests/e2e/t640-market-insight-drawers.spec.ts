import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

async function mockInsight(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-640 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/api/market-insight/context*', route => route.fulfill(json(F.CONTEXT_CONFIG)));
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
}

async function sideways(page: Page, root: string) {
  return page.locator(root).evaluateAll(els => els.flatMap(el => [...el.querySelectorAll('*')].filter(node => {
    const e = node as HTMLElement, x = getComputedStyle(e).overflowX;
    return (x === 'auto' || x === 'scroll') && e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 2 && e.checkVisibility();
  }).map(e => `${e.tagName.toLowerCase()}.${String(e.className).slice(0, 50)} ${e.scrollWidth}>${e.clientWidth}`)));
}

for (const width of [1280, 1673]) {
  test(`T-640 Market insight drawers and Reference fit at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height: width === 1280 ? 720 : 908});
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockInsight(page);
    await page.goto('/market-insight?mi=v2');
    await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});

    await page.locator('[aria-label="Questions"] [data-q="q2"]').focus();
    await page.keyboard.press('ArrowRight');
    await expect(page.locator('[aria-label="Questions"] [data-q="q3"]')).toHaveAttribute('aria-selected', 'true');
    const chain = page.locator('[data-drawer-launcher="chain"]');
    await chain.getByRole('button').focus();
    await page.keyboard.press('Enter');
    const chainDialog = page.locator('[data-drawer="chain"]');
    await expect(chainDialog).toBeVisible();
    const drawerBounds = await chainDialog.evaluate((drawer) => {
      const shell = drawer.closest('[data-shell="v2"]')!;
      const content = shell.querySelector(':scope > .app-content')!.getBoundingClientRect();
      const bounds = drawer.getBoundingClientRect();
      return {top: bounds.top, bottom: bounds.bottom, contentTop: content.top, contentBottom: content.bottom};
    });
    expect(drawerBounds.top, 'drawer starts below the fixed page tabs').toBeCloseTo(drawerBounds.contentTop, 0);
    expect(drawerBounds.bottom, 'drawer stops above the fixed status footer').toBeCloseTo(drawerBounds.contentBottom, 0);
    const closeChart = chainDialog.getByRole('button', {name: 'Close chart'});
    await expect(closeChart).toBeFocused();
    await expect(closeChart).toHaveCSS('outline-style', 'solid');
    await expect(chainDialog.getByText('Strike', {exact: true}).first()).toBeVisible();
    expect(await sideways(page, '[data-drawer="chain"]'), 'full option chain fits without an inner sideways scroller').toEqual([]);
    await expect(chainDialog).toHaveScreenshot(`chain-${width}.png`);
    await chainDialog.getByRole('group', {name: 'Metric'}).getByRole('button', {name: 'OI', exact: true}).click();
    expect(await sideways(page, '[data-drawer="chain"]'), 'selecting another chain metric still fits').toEqual([]);
    await chainDialog.getByRole('group', {name: 'Metric'}).getByRole('button', {name: 'Signals'}).click();
    await page.keyboard.press('Escape');
    await expect(chainDialog).toBeHidden();
    await expect(chain.getByRole('button')).toBeFocused();

    await page.locator('[aria-label="Questions"] [data-q="ref"]').click();   // T-895: rule readings merged into Reference
    await page.locator('[data-drawer-launcher="confluence"] button').click();
    const confluence = page.locator('[data-drawer="confluence"]');
    await expect(confluence).toBeVisible();
    await expect(confluence.getByRole('group', {name: 'Confluence columns'}).getByRole('button', {name: 'Key'})).toBeVisible();
    await expect(confluence.locator('th').first()).toContainText('Strike');
    expect(await sideways(page, '[data-drawer="confluence"]'), 'option confluence fits without an inner sideways scroller').toEqual([]);
    await expect(confluence).toHaveScreenshot(`confluence-${width}.png`);
    for (const columnChoice of ['Calls', 'Puts']) {
      await confluence.getByRole('group', {name: 'Confluence columns'}).getByRole('button', {name: columnChoice}).click();
      expect(await sideways(page, '[data-drawer="confluence"]'), `${columnChoice} columns fit`).toEqual([]);
    }
    await page.keyboard.press('Escape');

    await page.locator('[aria-label="Questions"] [data-q="ref"]').click();
    for (const name of ['Radar score breakdown (reference', 'OI-change premium flow (UNCALIBRATED)']) {   // T-898: was 'Seller view'
      const section = page.locator('details').filter({has: page.locator('summary').getByText(name, {exact: false})});
      await section.locator('summary').click();
      expect(await sideways(page, 'details[open]'), `${name} fits without sideways scroll`).toEqual([]);
    }
    const pageWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(pageWidth, 'opening a drawer does not widen the document').toBeLessThanOrEqual(width + 1);
  });
}
