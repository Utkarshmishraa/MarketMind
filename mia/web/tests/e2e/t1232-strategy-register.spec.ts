import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';
import {REGISTER} from './support/strategy-register-fixture';

// Owner 22 Oct 2026: "We must list out rules and strategies on our settings page with their performance as in how well
// they are doing and how we are improving the system." System → Kite, rules and data → Rules and strategies. Every
// backend body is a SIMULATED fixture (the register from tests/e2e/support/strategy-register-fixture.ts); anything
// unmocked is refused. Clock fixed to Thursday 22 Oct 2026, 19:30 IST (after the close, outside the freeze).
// On the old page every test fails: Settings had no "Rules and strategies" section.
// FUNCTIONAL: every family shows its stage word, live result or INSUFFICIENT, backtest verdict, trend and rule changes.
// UX: the stage counts strip and the stage chip on each card tell a trader at a glance what reaches the inbox.
const NOW = new Date('2026-10-22T19:30:00+05:30');
const ID = /\b(?:T|R|D|Q|S|L|B)-\d{3}/;
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mock(page: Page, register: unknown = REGISTER, status = 200) {
  const app = new URL(BASE_URL).origin;
  let reads = 0;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && (!url.pathname.startsWith('/api/') || url.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(url)) return route.fallback();
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasApiKey: true, hasAccessToken: true}));
    if (url.pathname.endsWith('/api/orchestrator/settings-overview')) return route.fulfill(json({settings: []}));
    if (url.pathname.endsWith('/api/orchestrator/strategy-register')) { reads += 1; return route.fulfill(json(register, status)); }
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  return () => reads;
}

async function openSection(page: Page) {
  await page.clock.setFixedTime(NOW);
  await page.goto('/system?view=settings');
  await page.getByRole('navigation', {name: 'Settings sections'}).getByRole('button', {name: 'Rules and strategies'}).click();
  const section = page.getByTestId('strategies-section');
  await expect(section).toBeVisible();
  return section;
}

for (const [name, size] of [['desktop', {width: 1366, height: 768}], ['phone', {width: 390, height: 844}]] as const) {
  test(`Rules and strategies lists every family with its stage, results and rule changes (${name})`, async ({page}) => {
    await page.setViewportSize(size);
    const reads = await mock(page);
    const section = await openSection(page);
    expect(reads(), 'read when the section opens').toBe(1);

    const cards = section.locator('[data-family]');
    await expect(cards).toHaveCount(4);
    await expect(section.getByTestId('stage-counts')).toContainText('NOT YET TESTED');   // T-1473: the UNCALIBRATED stage in words
    await expect(section.getByTestId('stage-counts')).toContainText('SHADOW');

    const breakout = section.locator('[data-family="BREAKOUT"]');
    await expect(breakout).toHaveAttribute('data-stage', 'UNCALIBRATED');
    await expect(breakout.getByRole('status', {name: /NOT YET TESTED/})).toBeVisible();   // T-1473: the UNCALIBRATED stage in words
    await expect(breakout.getByTestId('live-line')).toHaveText('T1 before stop 55% (95% 40%–69%) · expectancy +0.12 R after costs (95% -0.05 to +0.30) · n 42');
    await expect(breakout.getByTestId('trend-line')).toHaveText('better than the previous rules');
    await expect(breakout.getByTestId('backtest-line')).toContainText('FAILED');

    const ema = section.locator('[data-family="INTRADAY_44EMA_PULLBACK"]');
    await expect(ema.getByRole('status', {name: 'INSUFFICIENT'}).first()).toBeVisible();
    await expect(ema.getByTestId('live-line')).toHaveText('7 decided of 30 needed: no rate shown yet');
    await expect(ema.getByTestId('shadow-line')).toContainText('6 of 15 reached 1R before the stop');

    const positional = section.locator('[data-family="POSITIONAL_FOLLOWUP"]');
    await expect(positional.getByTestId('backtest-line')).toContainText('Not available');
    await expect(positional.getByTestId('backtest-line')).not.toContainText('UNAVAILABLE');

    await expect(section.locator('[data-family="S01_ORB"]').getByTestId('shadow-line'))
      .toContainText("research ledger: the signal engine's research ledger is not readable from this service");
    await expect(section.locator('[data-family="POSITIONAL_FOLLOWUP"] [role="status"][data-state="UNAVAILABLE"]').first())
      .toHaveText('Not available');
    await expect(section.locator('[data-family="POSITIONAL_FOLLOWUP"]').getByTestId('improvement-log')).toContainText('current version not recorded');

    const log = breakout.getByTestId('improvement-log');
    await log.locator('summary').click();
    await expect(log.locator('li').first()).toContainText('Setup score weights moved into config.');
    await expect(log.locator('li').first()).toHaveAttribute('title', /References: T-876/);

    await expect(section.getByRole('link', {name: 'Backtest results'})).toHaveAttribute('href', '/backtesting');
    await expect(section.getByRole('link', {name: 'Paper ledger'})).toHaveAttribute('href', '/paper-ledger');
    expect(await section.innerText(), 'no ticket id in visible text').not.toMatch(ID);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, 'no horizontal page scroll').toBeLessThanOrEqual(0);
  });
}

test('Rules and strategies cards stand in vertical columns, not full-width rows', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page);
  const section = await openSection(page);
  const boxes = await section.locator('[data-family]').evaluateAll(els => els.map(e => e.getBoundingClientRect().toJSON()));
  const width = await section.evaluate(e => e.getBoundingClientRect().width);
  expect(boxes.every(b => b.width < width * 0.75), 'no card spans the section').toBe(true);
  expect(new Set(boxes.map(b => Math.round(b.left))).size, 'more than one column').toBeGreaterThan(1);
});

test('Rules and strategies says UNAVAILABLE in words when the register cannot be read', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page, {detail: 'Strategy register unavailable'}, 503);
  const section = await openSection(page);
  await expect(section).toContainText('Rules and strategies unavailable');
  await expect(section).toContainText('Strategy register unavailable');
  await expect(section.locator('[data-family]')).toHaveCount(0);
});
