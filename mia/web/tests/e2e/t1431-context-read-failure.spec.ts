import {test, expect, type Page} from './support/test';
import {SHELL_NOW, indicesBody, mockShell} from './support/shell-fixtures';
import {mockConfigContext} from './support/config-context';

// T-1431 root cause (23 Oct 14:14, live): the header chip read "Kite STALE ... stale limit unavailable" on Options and
// Charts while Dashboard read OK. The limit comes from the config/context read (T-1208: GET /api/orchestrator/config-context,
// was /api/shell/context). That read used to resolve to null when it was slow (> 6 s on a heavy page) or failed, the null
// replaced the last good context and nothing re-read it, so the chip stayed on "limit unavailable" for the whole visit. Now a failed read throws (the last good context is kept)
// and is re-read every 10 s until it carries the limit. SIMULATED backends, fixed clock; quotes 22 s old are fresh under a 120 s limit.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const CONTEXT = {staleSeconds: 120};

async function open(page: Page, path: string) {
  await page.clock.setFixedTime(SHELL_NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await mockShell(page, {context: CONTEXT, indices: indicesBody({ageMs: 22_000})});
  await page.goto(path);
}
const chip = (page: Page) => page.getByTestId('market-panel').locator('[data-chip="kite"]');
// 24 Oct: "Kite OK" alone is also the chip before the index quotes arrive (quote age unavailable, no limit needed), so a
// spec that stopped there passed early and then raced the slow context read. The end state is the OK chip WITH the quote
// age judged against the limit ("Kite connected · ... quotes 22 s").
async function endsOnKiteOk(page: Page) {
  await expect(chip(page)).toHaveAttribute('title', /^Kite connected .*quotes 22 s/, {timeout: 25_000});
  await expect(chip(page)).toHaveText('Kite OK');
  await expect(chip(page)).not.toHaveAttribute('title', /limit unavailable/);
}

test('T-1431 a context read that fails is read again within 10 s; the chip ends on Kite OK, never stays on the unavailable limit', async ({page}) => {
  let calls = 0;
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page, {context: CONTEXT, indices: indicesBody({ageMs: 22_000})});
  await mockConfigContext(page, {handle: (route) => (++calls <= 1 ? route.fulfill({status: 503, body: 'busy'}) : route.fulfill(json(CONTEXT)))});
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/market-insight');
  await endsOnKiteOk(page);
  expect(calls).toBeGreaterThanOrEqual(2);
});

test('T-1431 a context read slower than the old 6 s limit still lands (Options under load)', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page, {context: CONTEXT, indices: indicesBody({ageMs: 22_000})});
  let first = true;
  await mockConfigContext(page, {handle: async (route) => {
    if (first) { first = false; await new Promise((resolve) => setTimeout(resolve, 7_500)); }
    await route.fulfill(json(CONTEXT));
  }});
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/chart');
  await page.getByTestId('live-chart-load').click();
  await endsOnKiteOk(page);
});

test('T-1431 a later failed re-read keeps the limit already known (tab hidden then shown)', async ({page}) => {
  await open(page, '/market-insight');
  await expect(chip(page)).toHaveText('Kite OK');
  await mockConfigContext(page, {handle: (route) => route.fulfill({status: 503, body: 'busy'})});
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.waitForTimeout(1500);
  await expect(chip(page)).toHaveText('Kite OK');
  await expect(chip(page)).not.toHaveAttribute('title', /limit unavailable/);
});

test('T-1431 the honest state stays when the context never carries the limit', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page, {context: {staleSeconds: null}, indices: indicesBody({ageMs: 22_000})});
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/market-insight');
  await expect(chip(page)).toHaveAttribute('title', /stale limit unavailable/);
});
