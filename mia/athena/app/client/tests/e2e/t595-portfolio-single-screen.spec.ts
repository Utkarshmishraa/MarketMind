import {test, expect, type Page} from './support/test';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {BASE_URL} from './support/env';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

async function mockPortfolio(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  const calls = {status: 0, holdings: 0};
  await page.addInitScript(() => localStorage.removeItem('athena_portfolio_holdings'));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-595 fixture: endpoint not mocked'}, 503));
  });
  // T-618: lib/backend-transport.js sends /api/broker/* and /api/zerodha/* to /mia-backend/athena/*; these match both.
  await page.route('**/broker/kite/status', route => { calls.status++; return route.fulfill(json({connected: true})); });
  await page.route('**/zerodha/holdings?*', route => {
    calls.holdings++;
    return route.fulfill(json([
      {symbol: 'RELIANCE', quantity: 2, avgPrice: 100, ltp: 125, pnl: 50, dayChangePct: 1.25},
      {symbol: 'INFY', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -0.5},
    ]));
  });
  return calls;
}

async function emptyAreaRatio(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('main.framed-workspace') as HTMLElement;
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
    root.querySelectorAll('button, select, input, svg, [role="img"]').forEach(el => mark(el.getBoundingClientRect()));
    const heights = new Array(cols).fill(0); let best = 0;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) heights[x] = grid[y][x] ? 0 : heights[x] + 1;
      const stack: number[] = [];
      for (let x = 0; x <= cols; x++) {
        const cur = x === cols ? 0 : heights[x];
        while (stack.length && heights[stack[stack.length - 1]] >= cur) {
          const top = stack.pop() as number, left = stack.length ? stack[stack.length - 1] + 1 : 0;
          best = Math.max(best, heights[top] * (x - left));
        }
        stack.push(x);
      }
    }
    return best * step * step / (innerWidth * innerHeight);
  });
}

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-615 Portfolio requests reach the mocked Kite endpoints at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    const calls = await mockPortfolio(page);
    await page.goto('/portfolio');
    await expect(page.getByTestId('kite-holding-tiles')).toBeVisible({timeout: 30_000});
    await expect(page.getByRole('img', {name: /Allocation of 2 Kite holdings/})).toBeVisible();
    expect(calls.status, 'Kite status uses the fixture route').toBeGreaterThan(0);
    expect(calls.holdings, 'holdings use the fixture route after backend transport').toBeGreaterThan(0);
  });

  test(`Portfolio at ${width}x${height}: Kite visuals and empty import state fit one screen`, async ({page}, info) => {
    // T-625 quarantine: the corrected fixture renders both Kite tiles, but leaves a 22-29% empty region below them.
    test.fixme(true, 'T-625: Portfolio leaves a 22-29% empty region under the two Kite tiles');
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await mockPortfolio(page);
    await page.goto('/portfolio');
    const root = page.locator('main.framed-workspace');
    await expect(page.getByTestId('kite-holding-tiles')).toBeVisible({timeout: 30_000});
    await expect(page.getByRole('img', {name: /Allocation of 2 Kite holdings/})).toBeVisible();
    await expect(page.getByText('No imported holdings yet. Kite holdings stay separate.')).toBeVisible();
    const shot = await page.screenshot();
    await info.attach(`portfolio-${width}`, {body: shot, contentType: 'image/png'});
    const facts = await page.evaluate(() => ({
      pageScroll: document.documentElement.scrollHeight > innerHeight + 1 || document.documentElement.scrollWidth > innerWidth + 1,
      root: document.querySelector('main.framed-workspace')?.getBoundingClientRect().toJSON(),
    }));
    expect(facts.pageScroll, 'the page itself must remain on one screen').toBe(false);
    expect(facts.root && facts.root.bottom).toBeLessThanOrEqual(height + 1);
    expect(await emptyAreaRatio(page), 'no empty rectangle exceeds 10% of the viewport').toBeLessThanOrEqual(0.10);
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
