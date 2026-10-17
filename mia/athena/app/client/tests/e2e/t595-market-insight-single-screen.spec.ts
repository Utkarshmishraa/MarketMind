import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

// T-595: mocked market payloads only; every unmocked backend request fails closed.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

async function mockInsight(page: Page, overrides: {
  session?: unknown; indices?: unknown | (() => unknown | Promise<unknown>); oi?: unknown | (() => unknown | Promise<unknown>);
} = {}) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  const fixture = async (value: unknown | (() => unknown | Promise<unknown>), fallback: unknown) =>
    typeof value === 'function' ? await value() : value ?? fallback;
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-595 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/api/market-insight/context*', route => route.fulfill(json(F.CONTEXT_CONFIG)));
  await page.route('**/api/market-insight/market/session*', async route => route.fulfill(json(await fixture(overrides.session, F.OPEN))));
  await page.route('**/api/market-insight/market/indices*', async route => route.fulfill(json(await fixture(overrides.indices, F.INDICES))));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', async route => route.fulfill(json(await fixture(overrides.oi, F.OI))));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
}

test('T-584 Market insight flashes only a changed spot cell and ages it after close', async ({page}) => {
  const updatedOi = {...F.OI, spot_price: F.OI.spot_price + 1};
  let oiReads = 0, changed = false;
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page, {oi: () => { oiReads += 1; return changed ? updatedOi : F.OI; }});
  await page.goto('/market-insight?mi=v2');

  const spot = page.locator('[data-card="spot"]');
  const value = spot.locator('[class*="bandValue"] > span');
  const expiry = page.locator('[data-card="expiry"] [class*="bandValue"] > span');
  await expect(spot.getByText('25,010.5')).toBeVisible({timeout: 30_000});
  const dayTone = await spot.locator('[class*="bandValue"]').evaluate(element => getComputedStyle(element).color);
  changed = true;
  await page.getByRole('button', {name: 'Refresh', exact: true}).click();
  await expect.poll(() => oiReads, {timeout: 5_000}).toBeGreaterThanOrEqual(2);
  await expect(spot.locator('[class*="bandValue"]')).toContainText('25,011.5');
  await expect(value).toHaveAttribute('data-tick-flash', 'up');
  await expect(expiry.locator('[data-tick-flash]')).toHaveCount(0);
  await expect(spot.locator('[class*="bandValue"]')).toHaveCSS('color', dayTone);
  await expect(value).not.toHaveAttribute('data-tick-flash', 'up', {timeout: 1_000});
});

test('T-584 Market insight uses fixed-size value, basis and age skeletons while the first index response waits', async ({page}) => {
  let releaseIndices!: () => void;
  const pending = new Promise<void>(resolve => { releaseIndices = resolve; });
  await page.setViewportSize({width: 1366, height: 768});
  await mockInsight(page, {indices: async () => { await pending; return F.INDICES; }});
  await page.goto('/market-insight?mi=v2');

  const spot = page.locator('[data-card="spot"]');
  const skeletons = spot.locator('[data-skeleton]');
  await expect(skeletons).toHaveCount(3);
  const dimensions = await skeletons.evaluateAll(items => items.map(item => {
    const box = item.getBoundingClientRect();
    return {height: box.height, width: box.width};
  }));
  expect(dimensions.every(box => box.height > 0 && box.width > 0), `placeholder boxes: ${JSON.stringify(dimensions)}`).toBe(true);
  releaseIndices();
  await expect(spot.locator('[data-skeleton]')).toHaveCount(0);
  await expect(spot.locator('[class*="bandValue"]')).toContainText('25,010.5');
});

test('T-584 closed Market insight shows a neutral CLOSED chip (T-895: the payload stamp, never a constant 15:30)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-07T18:05:00+05:30'));
  await mockInsight(page, {session: F.CLOSED});
  await page.goto('/market-insight?mi=v2');
  const spot = page.locator('[data-card="spot"]');
  await expect(spot.locator('[data-fresh]')).toHaveText('◷ CLOSED · time n/a', {timeout: 30_000});
  await expect(page.locator('[data-card="pcr"] [data-fresh]')).toHaveText('◷ CLOSED · as of 10:04');
  await expect(spot).toHaveAttribute('data-stale', 'false');
});

async function emptyAreaRatio(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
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
    root.querySelectorAll('button, select, input, svg, [role="img"], [data-viz]').forEach(el => mark(el.getBoundingClientRect()));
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
  test(`Market insight v2 at ${width}x${height}: OI visual and answer fit beneath the shell`, async ({page}, info) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockInsight(page);
    await page.goto('/market-insight?mi=v2');
    const root = page.getByTestId('market-insight-screen');
    await expect(root).toBeVisible({timeout: 30_000});
    await expect(page.getByRole('img', {name: /OI ladder/})).toBeVisible();   // T-895: the ladder replaced the butterfly
    // T-608: the questions are tabs (short label + the full question in the accessible name)
    await expect(page.getByRole('tab', {name: /Where is open interest concentrated\?/})).toBeVisible();
    await expect(page.locator('[data-drawer-launcher="oiTable"]')).toBeVisible();   // T-895: the strike table opens as a drawer
    const shot = await page.screenshot();
    await info.attach(`market-insight-v2-${width}`, {body: shot, contentType: 'image/png'});
    const facts = await page.evaluate(() => {
      const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
      const pageScroll = document.documentElement.scrollHeight > innerHeight + 1 || document.documentElement.scrollWidth > innerWidth + 1;
      const content = root.getBoundingClientRect();
      return {pageScroll, rootTop: content.top, rootBottom: content.bottom, viewport: innerHeight,
        visual: root.querySelector('[data-testid="mi-ladder"]')?.getBoundingClientRect().toJSON(),
        question: root.querySelector('[aria-label="Questions"]')?.getBoundingClientRect().toJSON()};
    });
    expect(facts.pageScroll, 'the page itself must remain on one screen').toBe(false);
    expect(facts.rootTop).toBeGreaterThanOrEqual(0);
    expect(facts.rootBottom).toBeLessThanOrEqual(height + 1);
    expect(facts.visual && facts.question && facts.question.x > facts.visual.x, 'the answer panel sits beside the OI chart').toBeTruthy();
    expect(await emptyAreaRatio(page), 'no empty rectangle exceeds 10% of the viewport').toBeLessThanOrEqual(0.10);
  });
}
