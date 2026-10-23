import {mkdir} from 'node:fs/promises';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {BASE_URL} from './support/env';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

async function mockPortfolio(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  const calls = {status: 0, holdings: 0};
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-595 fixture: endpoint not mocked'}, 503));
  });
  // T-618: lib/backend-transport.js sends /api/broker/* and /api/zerodha/* to /mia-backend/server/*; these match both.
  await page.route('**/broker/kite/status', route => { calls.status++; return route.fulfill(json({connected: true})); });
  await page.route('**/zerodha/holdings/manual', route => route.fulfill(json({rows: [], count: 0, source: 'manual-store', updatedAt: null, migratedAt: null, rupees: true})));
  await page.route('**/zerodha/holdings?*', route => {
    calls.holdings++;
    return route.fulfill(json([
      {symbol: 'RELIANCE', quantity: 3, settledQuantity: 2, t1Quantity: 1, pledgedQuantity: 1, avgPrice: 100, ltp: 125, pnl: 50, dayChangePct: 1.25},
      {symbol: 'INFY', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -0.5},
    ]));
  });
  return calls;
}

async function emptyAreaRatio(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('main[data-testid="portfolio-page"]') as HTMLElement;   // T-1394: Trades › Holdings
    const r = root.getBoundingClientRect(), step = 8;
    const cols = Math.ceil(r.width / step), rows = Math.ceil(r.height / step);
    const grid = Array.from({length: rows}, () => new Uint8Array(cols));
    const mark = (box: DOMRect) => {
      if (box.width < 1 || box.height < 1) return;
      const x0 = Math.max(0, Math.floor((box.left - r.left) / step)), x1 = Math.min(cols - 1, Math.floor((box.right - r.left) / step));
      const y0 = Math.max(0, Math.floor((box.top - r.top) / step)), y1 = Math.min(rows - 1, Math.floor((box.bottom - r.top) / step));
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) grid[y][x] = 1;
    };
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.textContent?.trim()) continue;
      const range = document.createRange(); range.selectNodeContents(node);
      for (const box of range.getClientRects()) mark(box);
    }
    // Kite tiles or the replacement scrollable holdings table, the allocation visual, and the folded no-import card are semantic surfaces.
    root.querySelectorAll('button, select, input, svg, [role="img"], [data-testid="kite-holding-tile"], [data-testid="kite-holding-tiles"], [data-testid="portfolio-empty-import"]').forEach(el => mark(el.getBoundingClientRect()));
    const heights = new Array(cols).fill(0); let best = 0;
    let bestBox: {left: number; top: number; width: number; height: number} | null = null;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) heights[x] = grid[y][x] ? 0 : heights[x] + 1;
      const stack: number[] = [];
      for (let x = 0; x <= cols; x++) {
        const cur = x === cols ? 0 : heights[x];
        while (stack.length && heights[stack[stack.length - 1]] >= cur) {
          const top = stack.pop() as number, left = stack.length ? stack[stack.length - 1] + 1 : 0;
          const area = heights[top] * (x - left);
          if (area > best) {
            best = area;
            bestBox = {left: left * step, top: (y - heights[top] + 1) * step,
              width: (x - left) * step, height: heights[top] * step};
          }
        }
        stack.push(x);
      }
    }
    return {ratio: best * step * step / (innerWidth * innerHeight), box: bestBox};
  });
}

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-615 Portfolio requests reach the mocked Kite endpoints at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    const calls = await mockPortfolio(page);
    await page.goto('/portfolio');
    // T-1394 port (spec 6.3): Portfolio is Trades › Holdings; the Kite holdings table is the "Kite holdings" card (each
    // holding also has its own card); the link to the trades page is "Trades › Today" (the old link carried a ticket id)
    await expect(page.getByTestId('kite-holding-tiles')).toBeVisible({timeout: 30_000});
    await expect(page.getByRole('img', {name: /Allocation of 2 Kite holdings/})).toBeVisible();
    const reliance = page.getByTestId('kite-holdings-table').getByTestId('kite-holding-tile').filter({hasText: 'RELIANCE'});
    await expect(reliance).toContainText('3 shares');
    await expect(reliance).toContainText('T1 1');
    await expect(reliance).toContainText('pledged 1');
    await expect(page.locator('[data-card="kite"]').getByRole('link', {name: 'Trades › Today'})).toHaveAttribute('href', '/personal-trades');
    expect(calls.status, 'Kite status uses the fixture route').toBeGreaterThan(0);
    expect(calls.holdings, 'holdings use the fixture route after backend transport').toBeGreaterThan(0);
  });

  test(`Portfolio at ${width}x${height}: Kite visuals and empty import state fit one screen`, async ({page}, info) => {
    // T-625: the empty import state must not force the Kite card to consume nearly all available height.
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await mockPortfolio(page);
    await page.goto('/portfolio');
    const root = page.locator('main[data-testid="portfolio-page"]');
    await expect(page.getByTestId('kite-holding-tiles')).toBeVisible({timeout: 30_000});
    await expect(page.getByRole('img', {name: /Allocation of 2 Kite holdings/})).toBeVisible();
    await expect(page.getByText('No imported holdings yet. Kite holdings stay separate.')).toBeVisible();
    const debugDir = process.env.T625_SCREENSHOT_DIR;
    if (debugDir) await mkdir(debugDir, {recursive: true});
    const shot = await page.screenshot({path: debugDir ? path.join(debugDir, `portfolio-${width}.png`) : undefined});
    await info.attach(`portfolio-${width}`, {body: shot, contentType: 'image/png'});
    const facts = await page.evaluate(() => ({
      pageScroll: document.documentElement.scrollHeight > innerHeight + 1 || document.documentElement.scrollWidth > innerWidth + 1,
      root: document.querySelector('main[data-testid="portfolio-page"]')?.getBoundingClientRect().toJSON(),
    }));
    expect(facts.pageScroll, 'the page itself must remain on one screen').toBe(false);
    expect(facts.root && facts.root.bottom).toBeLessThanOrEqual(height + 1);
    const emptyArea = await emptyAreaRatio(page);
    expect(emptyArea.ratio, `no empty rectangle exceeds 10% of the viewport; largest is ${JSON.stringify(emptyArea.box)}`).toBeLessThanOrEqual(0.10);
    // T-1576: every card has a slot of its own (no "More" card hiding one) and the Portfolio summary is not cut.
    // T-1577: the summary's empty state is one sentence under the card's own title (it was "Portfolio summary" three times),
    // and the import note says where imported holdings are kept (the MIA server since T-503, not this browser).
    await expect(root.locator('[data-card="more"]')).toHaveCount(0);
    const summary = root.locator('[data-card="summary"]');
    await expect(summary).not.toHaveAttribute('data-clipped', /.*/);
    await expect(summary.getByTestId('portfolio-summary-empty')).toHaveText('Totals appear after you add or upload holdings.');
    await expect(summary.getByText('Portfolio summary')).toHaveCount(1);
    await page.getByTestId('portfolio-empty-import').locator('summary').click();
    await expect(page.getByTestId('portfolio-empty-import')).toContainText('Imported holdings are saved by MIA on this machine, not in this browser.');
    await expect(page.getByText(/stored in this browser/)).toHaveCount(0);
  });
}

// T-618 visual regression: Portfolio on this fixture (two SIMULATED Kite holdings, fixed clock, every backend mocked).
for (const [width, height] of VISUAL_SIZES) {
  test(`visual: portfolio at ${width}x${height}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await mockPortfolio(page);
    await page.goto('/portfolio');
    await expect(page.getByRole('img', {name: /Allocation of 2 Kite holdings/})).toBeVisible({timeout: 30_000});
    await expect(page.getByText('No imported holdings yet. Kite holdings stay separate.')).toBeVisible();
    await expectScreen(page, `portfolio-${width}x${height}`);
  });
}
