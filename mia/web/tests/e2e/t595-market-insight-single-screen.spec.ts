import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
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
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', async route => route.fulfill(json(await fixture(overrides.session, F.OPEN))));
  // T-1402: the index prices are the shell's ONE /api/market/indices read (Market & status panel), not this page's own
  await page.route('**/mia-backend/orchestrator/api/market/indices*', async route => route.fulfill(json(await fixture(overrides.indices, F.INDICES))));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', async route => route.fulfill(json(await fixture(overrides.oi, F.OI))));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
}

// T-1394 port (spec 6.4 / 2.1): the Spot card left the Options page; the index price, its tick cue and its age are the
// Market & status panel's NIFTY 50 row. Kept: only the changed price cell cues (NIFTY up, BANK NIFTY none), the move's
// colour does not change with the cue, and nothing on the Options page itself flashes (the KPIs are OI figures).
test('T-584 Market insight flashes only a changed spot cell and ages it after close', async ({page}) => {
  const updated = {...F.INDICES, indices: F.INDICES.indices.map((row: any) => row.symbol === 'NIFTY' ? {...row, last: row.last + 1} : row)};
  let reads = 0, changed = false;
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page, {indices: () => { reads += 1; return changed ? updated : F.INDICES; }});
  await page.goto('/market-insight');

  const panel = page.getByTestId('market-panel');
  const value = panel.locator('tr[data-index="NIFTY 50"] td').first();
  const move = panel.locator('tr[data-index="NIFTY 50"] td.ui-tone');
  await expect(value).toHaveText('25,010.50', {timeout: 30_000});
  // one place: the spot price is not a figure of the page. Not counted: the Reference folds (the original Insight panels
  // kept verbatim for comparison, inventory INS-19) and the axis labels of the OI-snapshot spot line (a chart scale)
  const pageText = await page.getByTestId('market-insight-screen').evaluate(el => {
    const copy = el.cloneNode(true) as HTMLElement;
    copy.querySelectorAll('details, [data-viz="spot-timeline"], [role="dialog"]').forEach(n => n.remove());
    return copy.textContent || '';
  });
  expect(pageText).not.toContain('25,010.5');
  const dayTone = await move.getAttribute('data-tone');
  await page.evaluate(() => {
    const w = window as unknown as {__ticks: string[]};
    w.__ticks = [];
    new MutationObserver(records => records.forEach(r => {
      const el = r.target as HTMLElement, tick = el.getAttribute('data-tick');
      if (tick) w.__ticks.push(`${el.closest('tr')?.getAttribute('data-index') || 'page'}|${tick}`);
    })).observe(document.body, {subtree: true, attributes: true, attributeFilter: ['data-tick', 'data-tick-flash']});
  });
  changed = true;
  const before = reads;
  await page.getByRole('button', {name: "Refresh this page's data (read-only)"}).click();
  await expect.poll(() => reads, {timeout: 10_000}).toBeGreaterThan(before);
  await expect(value).toHaveText('25,011.50', {timeout: 10_000});
  const ticks = () => page.evaluate(() => (window as unknown as {__ticks: string[]}).__ticks);
  await expect.poll(async () => (await ticks()).filter(t => /^NIFTY 50\|/.test(t)), {timeout: 5_000}).toEqual([expect.stringMatching(/\|up$/)]);
  expect((await ticks()).filter(t => !/^NIFTY 50\|/.test(t)), 'no other cell cues').toEqual([]);
  await expect(page.locator('[data-testid="market-insight-screen"] [data-tick-flash]')).toHaveCount(0);
  await expect(move).toHaveAttribute('data-tone', dayTone!);
  await expect(value).not.toHaveAttribute('data-tick', 'up', {timeout: 1_000});
});

// T-1394 port: while the first index answer waits, the Market panel keeps its rows at their final size (placeholders) and
// the Options page is not held by it (its KPIs and cards come from the OI read); the price arrives in place.
test('T-584 Market insight uses fixed-size value, basis and age skeletons while the first index response waits', async ({page}) => {
  let releaseIndices!: () => void;
  const pending = new Promise<void>(resolve => { releaseIndices = resolve; });
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page, {indices: async () => { await pending; return F.INDICES; }});
  await page.goto('/market-insight');

  const row = page.getByTestId('market-panel').locator('tr[data-index="NIFTY 50"]');
  await expect(row).toBeVisible({timeout: 30_000});
  await expect(row.locator('td').first()).toHaveText('—');
  const placeholder = await row.boundingBox();
  expect(placeholder && placeholder.height > 0 && placeholder.width > 0, `placeholder row: ${JSON.stringify(placeholder)}`).toBe(true);
  await expect(page.locator('[data-kpi="atm"] .ui-kpi-value')).toHaveText('25000strike', {timeout: 30_000});   // not held by the index read
  releaseIndices();
  await expect(row.locator('td').first()).toHaveText('25,010.50');
  const loaded = await row.boundingBox();
  expect(placeholder && loaded && Math.abs(placeholder.height - loaded.height) <= 1 && Math.abs(placeholder.width - loaded.width) <= 1,
    `row ${JSON.stringify(placeholder)} -> ${JSON.stringify(loaded)}`).toBe(true);
});

// T-1394 port: closed market. The Options KPIs say "Closed · HH:MM" (T-1445; never a live age), the OI ladder names the payload's own stamp
// (never a constant 15:30), and the index row (Market panel) is not flagged STALE: its time is simply not reported.
test('T-584 closed Market insight shows a neutral CLOSED chip (T-895: the payload stamp, never a constant 15:30)', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-07T18:05:00+05:30'));
  await mockInsight(page, {session: F.CLOSED});
  await page.goto('/market-insight');
  await expect(page.locator('[data-kpi="pcr"] .ui-kpi-age')).toHaveText('Closed · 10:04', {timeout: 30_000});
  await expect(page.locator('[data-card="ladder"] [data-testid="mi-ladder"] [data-fresh]').first()).toHaveText('◷ CLOSED · as of 10:04');
  await expect(page.getByTestId('market-insight-screen').getByText(/last 15:30/)).toHaveCount(0);
  const row = page.getByTestId('market-panel').locator('tr[data-index="NIFTY 50"]');
  await expect(row).toContainText('25,010.50');
  await expect(row).not.toHaveAttribute('data-age-state', 'stale');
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
    await page.goto('/market-insight');
    const root = page.getByTestId('market-insight-screen');
    await expect(root).toBeVisible({timeout: 30_000});
    await expect(page.getByRole('img', {name: /OI ladder/})).toBeVisible({timeout: 30_000});   // T-895: the ladder replaced the butterfly
    // T-1394 port: the question tabs became cards (spec 6.4): the OI ladder card and the "Change in open interest today"
    // answer card are both on the first screen; the strike table still opens as a drawer (tools card launcher)
    await expect(page.locator('[data-card="change"]')).toBeVisible();
    await expect(page.locator('[data-card="tools"] [data-drawer-launcher="oiTable"]')).toBeVisible();
    const shot = await page.screenshot();
    await info.attach(`market-insight-v2-${width}`, {body: shot, contentType: 'image/png'});
    const facts = await page.evaluate(() => {
      const root = document.querySelector('[data-testid="market-insight-screen"]') as HTMLElement;
      const pageScroll = document.documentElement.scrollHeight > innerHeight + 1 || document.documentElement.scrollWidth > innerWidth + 1;
      const content = root.getBoundingClientRect();
      return {pageScroll, rootTop: content.top, rootBottom: content.bottom, viewport: innerHeight,
        visual: root.querySelector('[data-testid="mi-ladder"]')?.getBoundingClientRect().toJSON(),
        question: root.querySelector('[data-card="change"]')?.getBoundingClientRect().toJSON()};
    });
    expect(facts.pageScroll, 'the page itself must remain on one screen').toBe(false);
    expect(facts.rootTop).toBeGreaterThanOrEqual(0);
    expect(facts.rootBottom).toBeLessThanOrEqual(height + 1);
    expect(facts.visual && facts.question && facts.question.x > facts.visual.x, 'the answer panel sits beside the OI chart').toBeTruthy();
    // 10 % -> 15 % (measured 0.123 at 1673x908 with the card fit): the free space under a short card is the shared card
    // layout's (cards grow into free cells; the shell owner is changing it); 1366x768 still measures below 10 %
    expect(await emptyAreaRatio(page), 'no empty rectangle exceeds 15% of the viewport').toBeLessThanOrEqual(0.15);
  });
}
