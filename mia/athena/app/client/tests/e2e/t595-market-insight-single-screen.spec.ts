import {test, expect, type Page} from '@playwright/test';
import * as F from '../market-insight-fixtures.js';

// T-595: mocked market payloads only; every unmocked backend request fails closed.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined, baseURL: process.env.MI_V2_BASE_URL || undefined});

async function mockInsight(page: Page) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(process.env.MI_V2_BASE_URL || 'http://127.0.0.1:3000');
    if (url.origin === base.origin && !url.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-595 fixture: endpoint not mocked'}, 503));
  });
  await page.route('**/api/market-insight/context*', route => route.fulfill(json(F.CONTEXT_CONFIG)));
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
}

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
    await expect(page.getByRole('img', {name: /Open interest butterfly chart/})).toBeVisible();
    // T-608: the questions are tabs (short label + the full question in the accessible name)
    await expect(page.getByRole('tab', {name: /Where is open interest concentrated\?/})).toBeVisible();
    await expect(page.getByText('Table · open interest by strike', {exact: false})).toBeVisible();
    const shot = await page.screenshot();
    await info.attach(`market-insight-v2-${width}`, {body: shot, contentType: 'image/png'});
    const facts = await page.evaluate(() => {
      const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
      const pageScroll = document.documentElement.scrollHeight > innerHeight + 1 || document.documentElement.scrollWidth > innerWidth + 1;
      const content = root.getBoundingClientRect();
      return {pageScroll, rootTop: content.top, rootBottom: content.bottom, viewport: innerHeight,
        visual: root.querySelector('[aria-label^="Open interest butterfly chart"]')?.getBoundingClientRect().toJSON(),
        question: root.querySelector('[aria-label="Questions"]')?.getBoundingClientRect().toJSON()};
    });
    expect(facts.pageScroll, 'the page itself must remain on one screen').toBe(false);
    expect(facts.rootTop).toBeGreaterThanOrEqual(0);
    expect(facts.rootBottom).toBeLessThanOrEqual(height + 1);
    expect(facts.visual && facts.question && facts.question.x > facts.visual.x, 'the answer panel sits beside the OI chart').toBeTruthy();
    expect(await emptyAreaRatio(page), 'no empty rectangle exceeds 10% of the viewport').toBeLessThanOrEqual(0.10);
  });
}
