import {test, expect, type Page} from './support/test';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH} from './support/config-context';
import {VISUAL, linuxOnly, shellSettled} from './support/visual';

const NOW = '2026-10-08T11:41:58+05:30';
const QUOTE = '2026-10-08T07:24:58+05:30';

async function mockPhone(page: Page) {
  await page.setViewportSize({width: 375, height: 812});
  await page.clock.setFixedTime(new Date(NOW));
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    if (!p.startsWith('/api/') && !p.startsWith('/mia-backend/')) return route.continue();
    if (p === SHELL_MACHINE_PATH) return route.continue();
    if (p.endsWith(CONFIG_CONTEXT_PATH)) return route.fallback();
    if (p.endsWith('/settings-overview')) return route.fulfill({json: {settings: [
      {id: 'rules.trading_mode', display: 'SHADOW'},
    ]}});
    if (p.endsWith('/kite/status')) return route.fulfill({json: {connected: true, hasCredentials: true}});
    if (p.endsWith('/session/mode')) return route.fulfill({json: {mode: 'LIVE', session: 'ACTIVE', trading_day: true, calendar_verified: true}});
    if (p.endsWith('/market/indices')) return route.fulfill({json: {
      source: 'SIMULATED', indices: ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map((symbol, i) => ({
        symbol, last: 25184.3 + i * 1000, change: 104.7, percent_change: .42,
        low: 25061 + i * 1000, high: 25201 + i * 1000, previous_close: 25079.6 + i * 1000,
        open: 25090 + i * 1000, timestamp: QUOTE,
      })),
    }});
    return route.fulfill({status: 503, json: {detail: 'SIMULATED: endpoint not used by this test'}});
  });
}

for (const path of ['/dashboard', '/ai/news']) {
  test(`phone keeps status words and quote data readable on ${path}`, async ({page}) => {
    await mockPhone(page);
    await page.goto(path);
    // T-1399: the status words are in the Market panel, which is the sideways ticker under the header on the phone
    const mode = page.locator('[data-testid="market-panel"] [data-chip="mode"]');
    await expect(mode).toHaveText('Mode —');   // T-1399: an unreported mode, full words in its title
    await expect(mode).toHaveAttribute('title', 'mode UNAVAILABLE');
    const clipped = await page.locator('[data-testid="market-panel"] [data-chip]').evaluateAll(chips =>
      chips.filter(el => el.checkVisibility() && el.scrollWidth > el.clientWidth + 1).map(el => el.getAttribute('data-chip')));
    expect(clipped, 'every visible status chip fits').toEqual([]);
    expect(await mode.innerText()).not.toContain('fwd');   // T-1183: forwarding is retired, the pill carries no forwarding state
    if (path.startsWith('/dashboard')) {
      // T-1394 port: the index tiles are the NIFTY 50 / NIFTY BANK day cards, the first cards of the phone stack (the
      // Indices section); the price is shown once, in the Market panel; the card keeps today's shape, range and age
      const tile = page.locator('[data-card="n50"]');
      await tile.scrollIntoViewIfNeeded();
      await expect(tile.locator('.ui-card-head')).toBeInViewport({ratio: 1});
      await expect(page.locator('.ui-grid > .ui-card').first()).toHaveAttribute('data-card', 'n50');
      await expect(page.locator('.ui-grid > .ui-card').nth(1)).toHaveAttribute('data-card', 'bank');
      await expect(page.getByTestId('market-panel').locator('tr[data-index="NIFTY 50"]')).toContainText('25,184.30');
      await expect(tile).not.toContainText('25,184.30');
      await expect(tile.locator('.ui-card-head .ui-age')).toContainText('4 h');   // the shared age format: 'STALE 4 h'
      const rangeClip = await page.locator('[data-testid="index-levels"], [data-card="n50"] .ui-card-title, [data-card="bank"] .ui-card-title').evaluateAll(spans =>
        spans.filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.textContent));
      expect(rangeClip, 'low/high figures fit without clipping').toEqual([]);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)).toBe(false);
  });
}


test('visual: phone dashboard shows index data first', VISUAL, async ({page}) => {
  linuxOnly();
  await mockPhone(page);
  await page.goto('/dashboard');
  await expect(page.locator('[data-chip="mode"]')).toHaveAttribute('title', 'mode UNAVAILABLE');
  await expect(page.locator('[data-card="n50"] .ui-card-head .ui-age')).toContainText('4 h');   // the shared age format: 'STALE 4 h'
  await page.mouse.move(0, 0);
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  // Release SHA varies by commit and has its own shell-version regression.
  await shellSettled(page);
  await expect(page).toHaveScreenshot('dashboard-phone-data-first.png', {mask: [page.getByTestId('marketmind-version')]});
});
