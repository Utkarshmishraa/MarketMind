import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {BOARD_AI_OFF, BOARD_AI_ON, BOARD_AT, NEWS_BODY} from './support/ops-board-fixture';

// T-1217 / T-1219 (owner 22 Oct 2026): "make it look like a professional AI Admin board with details in cards where user
// can track each system performance ... it should open inside the existing app (currently it opens another page)".
// Every backend body is a SIMULATED fixture (tests/e2e/support/ops-board-fixture.ts); anything unmocked is refused.
// Clock fixed to Thursday 22 Oct 2026, 11:00 IST. Fails on the old app: there was no /ai page, no AI tab and the footer's
// "AI & Data (AIAD) ↗" opened the separate AIAD app in a new tab.
// FUNCTIONAL: only the AI service card and AI-specific figures live here; the platform cards live on System.
// AI off is said in words with the command to start it, and News & knowledge stays one tab away.
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mock(page: Page, board: unknown = BOARD_AI_ON) {
  const app = new URL(BASE_URL).origin;
  let boardReads = 0;
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await page.addInitScript(() => {
    (window as unknown as {__copied: string[]}).__copied = [];
    Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
      writeText: async (text: string) => { (window as unknown as {__copied: string[]}).__copied.push(text); },
    }});
  });
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && (!url.pathname.startsWith('/api/') || url.pathname === '/api/shell/context')) return route.continue();
    if (url.pathname.endsWith('/api/operations/board')) { boardReads += 1; return route.fulfill(json(board)); }
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasCredentials: true}));
    if (url.pathname.endsWith('/news')) return route.fulfill(json(NEWS_BODY));
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  return () => boardReads;
}

const PLATFORM_SYSTEMS = ['decisions', 'live-signals', 'market-data', 'server', 'trades', 'jobs', 'web'];

test('T-1217 the AI tab opens the board inside the app', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page);
  await page.goto('/dashboard');
  const tabs = page.getByRole('navigation', {name: 'Page tabs'});
  await expect(tabs.getByRole('link', {name: 'News', exact: true})).toHaveCount(0);   // News left the trading tabs
  await tabs.getByRole('link', {name: 'AI', exact: true}).click();
  await expect(page).toHaveURL(/\/ai$/);
  await expect(tabs.getByRole('link', {name: 'AI', exact: true})).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('heading', {name: 'AI', level: 1, exact: true})).toHaveCount(1);
  await expect(page).toHaveTitle('AI · MarketMind');
});

test('T-1278 AI and News have one shell entry, with News inside the AI tabs', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page);
  await page.goto('/ai/news');
  const shell = page.locator('[data-shell="app"]');
  const header = shell.getByRole('navigation', {name: 'Page tabs'});
  const footer = shell.getByRole('navigation', {name: 'Other pages'});
  await expect(header.locator('a[href="/ai"]')).toHaveCount(1);
  await expect(header.locator('a[href="/ai/news"]')).toHaveCount(0);
  await expect(footer.locator('a[href="/ai"], a[href="/ai/news"]')).toHaveCount(0);
  const newsLinks = page.locator('a[href="/ai/news"]');
  await expect(newsLinks).toHaveCount(1);
  await expect(page.getByRole('navigation', {name: 'AI pages'}).locator('a[href="/ai/news"]')).toHaveCount(1);
});

test('T-1278 Backtest links to News & knowledge once and has no Knowledge card', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page);
  await page.goto('/backtesting');
  const main = page.locator('main');
  await expect(main.getByRole('link', {name: 'News & knowledge'})).toHaveAttribute('href', '/ai/news');
  await expect(main.locator('a[href="/ai/news"]')).toHaveCount(1);
  await expect(main.getByRole('heading', {name: 'Knowledge'})).toHaveCount(0);
  await expect(page.getByTestId('knowledge-card')).toHaveCount(0);
});

test('T-1217 shortcut g a opens the AI board, g n the News page under AI', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page);
  await page.goto('/dashboard');
  await expect(page.getByRole('navigation', {name: 'Page tabs'})).toBeVisible();
  await page.keyboard.press('g');
  await page.keyboard.press('a');
  await expect(page).toHaveURL(/\/ai$/);
  await page.keyboard.press('g');
  await page.keyboard.press('n');
  await expect(page).toHaveURL(/\/ai\/news$/);
});

for (const [name, size] of [['desktop', {width: 1366, height: 768}], ['phone', {width: 390, height: 844}]] as const) {
  test(`T-1286 AI shows its own service and figures only (${name})`, async ({page}) => {
    await page.setViewportSize(size);
    const reads = await mock(page);
    await page.goto('/ai');
    await expect(page.getByTestId('system-card-ai')).toBeVisible();
    await expect(page.locator('[data-testid^="system-card-"]')).toHaveCount(1);
    for (const id of PLATFORM_SYSTEMS) await expect(page.getByTestId(`system-card-${id}`)).toHaveCount(0);
    await expect(page.getByTestId('board-overall')).toHaveCount(0);
    await expect(page.getByTestId('board-kite')).toHaveCount(0);
    await expect(page.getByTestId('board-watchdog')).toHaveCount(0);
    await expect(page.getByTestId('board-incidents')).toHaveCount(0);

    // AI section
    await expect(page.locator('#ai-model')).toContainText('READY');
    await expect(page.locator('#ai-model')).toContainText('qwen2.5:7b-instruct');
    await expect(page.locator('#ai-model')).toContainText('4.5 GB');
    await expect(page.locator('#ai-answers')).toContainText('6.4 s');
    await expect(page.locator('#ai-usefulness')).toContainText('88 %');
    await expect(page.getByTestId('ai-helped').getByRole('row', {name: /alert_explain/})).toContainText('41');
    await expect(page.locator('#ai-jobs')).toContainText('Decision evidence intake');
    await expect(page.getByTestId('knowledge-card')).toHaveCount(0);
    await expect(page.getByTestId('ai-off-message')).toHaveCount(0);

    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'no sideways scroll').toBe(true);
    expect(reads(), 'the page reads the one board endpoint').toBeGreaterThanOrEqual(1);
  });
}

test('T-1219 AI off: the plain message, UNAVAILABLE, the copy-able mm ai on command, and system cards still working', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page, BOARD_AI_OFF);
  await page.goto('/ai');
  await expect(page.getByTestId('ai-off-message')).toHaveText('AI is off (on demand; trading never waits on it)');
  await expect(page.locator('#ai-off [data-state="UNAVAILABLE"]')).toBeVisible();
  await expect(page.getByTestId('ai-on-command')).toHaveText('mm ai on');
  await page.getByRole('button', {name: 'Copy the command mm ai on'}).click();
  await expect(page.getByRole('button', {name: 'Copy the command mm ai on'})).toHaveText('Copied');
  expect(await page.evaluate(() => (window as unknown as {__copied: string[]}).__copied)).toEqual(['mm ai on']);
  // T-1221 (owner approved 22 Oct): Start AI exists but is disabled while the AI service does not answer (/ai/model unmocked)
  await expect(page.locator('#ai-start').getByRole('button', {name: 'Start AI'})).toBeDisabled();
  // the AI card says UNAVAILABLE; platform cards live on System
  await expect(page.getByTestId('system-card-ai')).toHaveAttribute('data-health', 'UNAVAILABLE');
  await expect(page.locator('#system-ai')).toContainText('AI is off (on demand; trading never waits on it)');
  for (const id of PLATFORM_SYSTEMS) await expect(page.getByTestId(`system-card-${id}`)).toHaveCount(0);
  await expect(page.getByTestId('knowledge-card')).toHaveCount(0);
  await expect(page.locator('#ai-model')).toHaveCount(0);
});

test('T-1217 a failed board read says so in words, never a green board', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mock(page, {schema: 'something-else'});
  await page.goto('/ai');
  await expect(page.locator('[data-ui="error-state"]')).toContainText('Board unavailable');
  await expect(page.locator('[data-testid^="system-card-"]')).toHaveCount(0);
});
