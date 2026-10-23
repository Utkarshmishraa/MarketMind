import {test, expect, type Page} from './support/test';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {BASE_URL} from './support/env';
import {AT, INDICES, MEMBERS, MONITOR, SECTORS, change, idx, mockBackends, option} from './support/dashboard-fixtures';

// T-552 (user/client 9 Oct 15:45): Dashboard fits one screen with no wasted space at 1366x768 and 1673x908 (the live
// machine), and still at 1920x1080. SIMULATED payloads only: every backend request is answered here (a catch-all refuses
// anything unmocked), so no live market data and no live personal P&L is read or captured. The clock is fixed to a
// trading-day session time so the run is deterministic. Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t552-dashboard-single-screen   (the gate: bash scripts/client-e2e.sh)
// DASH_SHOTS=<dir> (and DASH_TAG=before|after) also writes the screenshots.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});


// T-621: exercise dense, realistic money values and long sector labels against the same mocked sources at each audited width.
for (const [width, height] of [[1280, 720], [1366, 768], [1536, 730], [1536, 864], [1673, 908]] as const) {
  test(`T-621 dashboard money and sector labels fit at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    const longValues = {...MONITOR, closed_today: {day: {trades: 278, closed_net: -123456789.12, unrealised: 98765432.1, open_legs: 45}}};
    await mockBackends(page, longValues);
    await page.goto('/dashboard');
    const desk = page.getByTestId('your-day-tiles');
    await expect(desk).toBeVisible({timeout: 30_000});
    const facts = await page.evaluate(() => {
      const root = document.querySelector('main[data-phase]') as HTMLElement;
      const money = [...root.querySelectorAll<HTMLElement>('[data-testid="your-day-tiles"] b')];
      const clippedMoney = money.filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.textContent);
      const sectors = [...root.querySelectorAll<HTMLElement>('[data-testid="sector-bars"] li')];
      const overlappingSectorNames = sectors.flatMap(row => {
        const name = row.querySelector<HTMLElement>('span:first-child');
        if (!name) return [];
        const rowBox = row.getBoundingClientRect(), nameBox = name.getBoundingClientRect();
        return nameBox.bottom > rowBox.bottom + 1 ? [name.textContent] : [];
      });
      const movers = [...root.querySelectorAll<HTMLElement>('.barList')];
      const overflowingMovers = movers.filter(el => el.scrollWidth > el.clientWidth + 1).length;
      return {clippedMoney, overlappingSectorNames, overflowingMovers};
    });
    expect(facts.clippedMoney, 'all Dashboard money values are visible in full').toEqual([]);
    expect(facts.overlappingSectorNames, 'sector labels remain inside their own rows').toEqual([]);
    expect(facts.overflowingMovers, 'mover values fit without sideways scrolling').toBe(0);
    const readability = await page.evaluate(() => {
      const brokenWords: string[] = [], clipped: string[] = [];
      document.querySelectorAll<HTMLElement>('[data-testid="sector-bars"] li').forEach(row => {
        const name = row.querySelector<HTMLElement>('span:first-child')!;
        const text = name.firstChild!;
        for (const match of name.textContent!.matchAll(/\S+/g)) {
          const range = document.createRange();
          range.setStart(text, match.index!); range.setEnd(text, match.index! + match[0].length);
          if (range.getClientRects().length !== 1) brokenWords.push(match[0]);
        }
        if (name.scrollHeight > name.clientHeight + 1 || name.scrollWidth > name.clientWidth + 1) clipped.push(name.textContent!);
        const count = row.querySelector('small')!;
        const list = row.parentElement!;
        if (count.getBoundingClientRect().right > list.getBoundingClientRect().left + list.clientWidth + 1) clipped.push('sector count');
      });
      document.querySelectorAll<HTMLElement>('[data-testid="movers-bars"] li > button').forEach(button => {
        if (button.scrollWidth > button.clientWidth + 1) clipped.push(button.textContent!);
      });
      return {brokenWords, clipped};
    });
    expect(readability.brokenWords, 'sector words never break mid-letter').toEqual([]);
    expect(readability.clipped, 'names, counts and complete mover symbols stay readable').toEqual([]);

  });
}

test('dashboard v2 changes the heatmap index using the mocked Kite catalogue', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/dashboard');

  await expect(page.getByTestId('your-day-tiles')).toContainText('−₹331.96');
  await expect(page.getByTestId('your-day-tiles')).not.toContainText('UNAVAILABLE');

  const heatmap = page.getByTestId('heatmap');
  await expect(heatmap.getByRole('button', {name: /^HDFCBANK/})).toBeVisible();
  const index = page.getByLabel('Heatmap index');
  await index.selectOption({label: 'NIFTY BANK'});
  await expect(page.getByRole('region', {name: 'NIFTY BANK companies, price move only'})).toBeVisible();
  await expect(heatmap.getByRole('button', {name: /^HDFCBANK/})).toBeVisible();
  await expect(page.locator('main[data-phase]')).toBeVisible();
});

test('dashboard labels fresh pre-open index data and preserves small point-derived percentages', async ({page}) => {
  const stamp = '2026-10-08T09:09:30+05:30';
  const preopen = {...INDICES, orchestrator: {status: 'VALID', observed_at: stamp}, indices: [
    idx('NIFTY', 22363.8, 0.45, 0, 22363.35, 22363.8, 22363.8, 22363.35),
    idx('BANKNIFTY', 54901.3, -16.7, 0, 54918, 54901.3, 54901.3, 54918),
    idx('FINNIFTY', 24833.7, -32.65, 0, 24866.35, 24833.7, 24833.7, 24866.35),
    idx('MIDCPNIFTY', 13628.9, -5.1, 0, 13634, 13628.9, 13628.9, 13634),
  ].map(row => ({...row, timestamp: stamp}))};
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T09:10:00+05:30'));
  await mockBackends(page);
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route =>
    route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(preopen)}));

  await page.goto('/dashboard');
  const main = page.locator('main[data-phase]');
  await expect(main).toContainText('pre-open · as of 09:09:30 · 30 s');
  await expect(main).toContainText('0.002%');
  await expect(main).toContainText('Indicative pre-open');
  await expect(main).not.toContainText('last session close · Wed 07 Oct');
  await expect(main).toContainText(/L\s+—\s*H\s+—/);
});

test('T-1086 Dashboard keeps last-session index moves and result colours before the first tick', async ({page}) => {
  const friday = '2026-10-16';
  const previous = {...INDICES, indices: INDICES.indices.map((row, i) => ({...row,
    change: 0, percent_change: 0, last_session: {date: friday, close: row.last,
      previous_close: row.last - (i === 1 ? -5.2 : 148.8), change: i === 1 ? -5.2 : 148.8,
      change_pct: i === 1 ? -0.04 : 0.65}}))};
  await page.setViewportSize({width: 1366, height: 768});
  await mockBackends(page);
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill({status: 200,
    contentType: 'application/json', body: JSON.stringify(previous)}));

  for (const at of ['2026-10-19T06:30:00+05:30', '2026-10-19T08:00:00+05:30']) {
    await page.clock.setFixedTime(new Date(at));
    await page.goto('/dashboard');
    const main = page.locator('main[data-phase]');
    await expect(main).toContainText('last session · 2026-10-16');
    // T-1399: the index move (points and %) is shown once, in the Market & status panel, labelled with its session
    const panel = page.getByTestId('market-panel');
    await expect(panel.locator('tr[data-index="NIFTY 50"]')).toHaveAttribute('title', /^\+148\.80 pts · last session · 2026-10-16$/);
    await expect(panel.locator('tr[data-index="NIFTY 50"]')).toContainText('▲ +0.65%');
    await expect(panel.locator('tr[data-index="BANK NIFTY"]')).toHaveAttribute('title', /^−5\.20 pts · last session/);
    await expect(panel.locator('tr[data-index="BANK NIFTY"]')).toContainText('▼ −0.04%');
    await expect(main.locator('[class*="idxTile"]').first()).toContainText('last session · 2026-10-16');
    await expect(main.locator('[class*="idxTile"][data-dir="up"]').first()).toBeVisible();
    await expect(main.locator('[class*="idxTile"][data-dir="down"]').first()).toBeVisible();
  }
});

test('T-533 dashboard index labels and ranges remain readable at desktop widths', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);

  for (const [width, height] of [[1366, 768], [1920, 1080]] as const) {
    await page.setViewportSize({width, height});
    await page.goto('/dashboard');
    await expect(page.getByTestId('index-range')).toHaveCount(4);
    await expect(page.getByRole('button', {name: /^HDFCBANK/})).toBeVisible({timeout: 30_000});

    const indexNames = await page.locator('main[data-phase] [class*="idxName"]').evaluateAll(elements =>
      elements.map(element => {
        const node = element as HTMLElement;
        const style = getComputedStyle(node);
        return {text: node.textContent?.trim(), title: node.title, whiteSpace: style.whiteSpace, fontSize: style.fontSize};
      }));
    expect(indexNames, `index names at ${width}px`).toHaveLength(4);
    expect(indexNames.map(({text}) => text)).toEqual([
      'NIFTY 50', 'NIFTY BANK', 'NIFTY FINANCIAL SERVICES', 'NIFTY MIDCAP SELECT',
    ]);
    expect(indexNames.every(({whiteSpace}) => whiteSpace === 'nowrap'), `single-line index names at ${width}px`).toBe(true);
    expect(indexNames.every(({title, text}) => title === text), `full index names at ${width}px`).toBe(true);
    expect(indexNames.every(({fontSize}) => fontSize === '13px'), `13 px index names at ${width}px`).toBe(true);

    const ranges = await page.locator('main[data-phase] [class*="idxRange"]').evaluateAll(elements =>
      elements.map(element => {
        const node = element as HTMLElement;
        const bounds = [...node.children].map(child => child.textContent?.trim() || '');
        return {bounds, clientWidth: node.clientWidth, scrollWidth: node.scrollWidth,
          clipped: node.scrollWidth > node.clientWidth + 1};
      }));
    expect(ranges, `index day ranges at ${width}px`).toHaveLength(4);
    expect(ranges.every(({bounds}) => bounds.length === 2 && /^L\s+.+$/.test(bounds[0]) && /^H\s+.+$/.test(bounds[1])),
      `both day-range bounds at ${width}px: ${JSON.stringify(ranges)}`).toBe(true);
    expect(ranges.every(({clipped}) => !clipped), `day-range bounds fit at ${width}px: ${JSON.stringify(ranges)}`).toBe(true);

    const symbols = await page.locator('main[data-phase] [class*="tileSym"]').evaluateAll(elements =>
      elements.map(element => getComputedStyle(element).fontSize));
    expect(symbols.length, 'heatmap fixture renders symbols').toBeGreaterThan(0);
    expect(symbols.every(size => size === '13px'), `13 px heatmap symbols at ${width}px`).toBe(true);
  }
});

test('T-584 Dashboard changes only the ticking index cell and reserves final-size skeleton tiles', async ({page}) => {
  const width = 1366, height = 768;
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);

  // The shell strip and Dashboard share one React Query entry, so this holds their single initial index read.
  let releaseIndices!: () => void;
  const firstIndexResponse = new Promise<void>(resolve => { releaseIndices = resolve; });
  let indexRequests = 0, changed = false;
  const nextIndices = {...INDICES, indices: INDICES.indices.map(row => row.symbol === 'NIFTY' ? {...row, last: row.last + 1} : row)};
  const json = (body: unknown) => ({contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/mia-backend/orchestrator/api/market/indices*', async route => {
    indexRequests += 1;
    await firstIndexResponse;
    await route.fulfill(json(changed ? nextIndices : INDICES));
  });

  await page.goto('/dashboard');
  await expect(page.getByRole('status', {name: 'Loading indices'})).toBeVisible();
  const skeletons = page.locator('main[data-phase] [class*="idxTileSkeleton"]:not([class*="Group"])');
  await expect(skeletons).toHaveCount(4);
  const skeletonSizes = await skeletons.evaluateAll(items => items.map(item => {
    const box = item.getBoundingClientRect();
    return {width: box.width, height: box.height};
  }));

  releaseIndices();
  // T-1399: the price (and its tick cue) is shown once, in the Market & status panel; the tiles keep shape and range
  const panel = page.getByTestId('market-panel');
  const niftyValue = panel.locator('tr[data-index="NIFTY 50"] td').first();
  const bankValue = panel.locator('tr[data-index="BANK NIFTY"] td').first();
  await expect(niftyValue).toBeVisible({timeout: 30_000});
  await expect(niftyValue).toContainText('25,184.30', {timeout: 30_000});
  await expect.poll(() => page.evaluate(() => (window as any).__TANSTACK_QUERY_CLIENT__
    ?.getQueryCache().find({queryKey: ['orchestrator', '/api/market/indices']})?.state.fetchStatus), {timeout: 10_000}).toBe('idle');
  const loadedSizes = await page.locator('main[data-phase] [class*="idxTile"]:not([class*="Skeleton"])').evaluateAll(items => items.map(item => {
    const box = item.getBoundingClientRect();
    return {width: box.width, height: box.height};
  }));
  expect(loadedSizes).toHaveLength(4);
  expect(skeletonSizes.every((size, i) => Math.abs(size.width - loadedSizes[i].width) <= 1 && Math.abs(size.height - loadedSizes[i].height) <= 1),
    `skeleton ${JSON.stringify(skeletonSizes)} vs final tiles ${JSON.stringify(loadedSizes)}`).toBe(true);

  // T-787: the tick cue lives 400 ms; asserting it after the text assertion raced it under full-suite load (15 Oct).
  // Record every cue as it is set, then assert on the record: NIFTY flashed up, BANK never flashed.
  await page.evaluate(() => {
    const w = window as unknown as {__ticks: string[]};
    w.__ticks = [];
    new MutationObserver(records => records.forEach(r => {
      const el = r.target as HTMLElement, tick = el.getAttribute('data-tick');
      if (tick) w.__ticks.push(`${el.closest('tr')?.getAttribute('data-index') || ''}|${tick}`);
    })).observe(document.querySelector('[data-testid="market-panel"]')!, {subtree: true, attributes: true, attributeFilter: ['data-tick']});
  });
  const requestsBeforeChange = indexRequests;
  changed = true;
  // The shared query also listens to the shell's explicit refresh action; the fixture is independent of tab focus.
  await page.getByRole('button', {name: "Refresh this page's data (read-only)"}).click();
  await expect.poll(() => indexRequests, {timeout: 10_000}).toBeGreaterThan(requestsBeforeChange);
  // 16 Oct: 10/10 alone, but twice red in the parallel release gate (the refetch landed, the re-render came after the
  // 5 s default); the same 10 s budget as the request poll above, same content asserted
  await expect(niftyValue).toContainText('25,185.30', {timeout: 10_000});
  const ticks = () => page.evaluate(() => (window as unknown as {__ticks: string[]}).__ticks);
  await expect.poll(async () => (await ticks()).filter(t => /^NIFTY 50/.test(t)), {timeout: 5_000}).toEqual([expect.stringMatching(/\|up$/)]);
  expect((await ticks()).filter(t => /^BANK NIFTY/.test(t))).toEqual([]);
  await expect(bankValue).not.toHaveAttribute('data-tick');
  await expect(niftyValue).not.toHaveAttribute('data-tick', 'up', {timeout: 1_000});
});

/** Largest axis-aligned rectangle inside the dashboard with no content (text, controls, visuals), in px². */
async function layoutFacts(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('main[data-phase]') as HTMLElement;
    const r = root.getBoundingClientRect();
    const box = {x0: Math.max(0, r.left), y0: Math.max(0, r.top), x1: Math.min(innerWidth, r.right), y1: Math.min(innerHeight, r.bottom)};
    const cell = 8, cols = Math.ceil((box.x1 - box.x0) / cell), rows = Math.ceil((box.y1 - box.y0) / cell);
    const grid = Array.from({length: rows}, () => new Uint8Array(cols));
    const mark = (q: DOMRect) => {
      if (q.width < 1 || q.height < 1) return;
      const c0 = Math.max(0, Math.floor((q.left - box.x0) / cell)), c1 = Math.min(cols - 1, Math.floor((q.right - box.x0) / cell));
      const r0 = Math.max(0, Math.floor((q.top - box.y0) / cell)), r1 = Math.min(rows - 1, Math.floor((q.bottom - box.y0) / cell));
      for (let y = r0; y <= r1; y++) for (let x = c0; x <= c1; x++) grid[y][x] = 1;
    };
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.textContent || !n.textContent.trim()) continue;
      const range = document.createRange(); range.selectNodeContents(n);
      for (const q of range.getClientRects()) mark(q);
    }
    root.querySelectorAll('button, select, input, svg, [role="img"], [data-viz]').forEach(el => mark(el.getBoundingClientRect()));
    // maximal empty rectangle (histogram method)
    const h = new Array(cols).fill(0); let best = 0;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) h[x] = grid[y][x] ? 0 : h[x] + 1;
      const stack: number[] = [];
      for (let x = 0; x <= cols; x++) {
        const cur = x === cols ? 0 : h[x];
        while (stack.length && h[stack[stack.length - 1]] >= cur) {
          const top = stack.pop() as number; const left = stack.length ? stack[stack.length - 1] + 1 : 0;
          best = Math.max(best, h[top] * (x - left));
        }
        stack.push(x);
      }
    }
    const scrollers = [document.documentElement, root, root.parentElement as HTMLElement]
      .filter(el => el.scrollHeight > el.clientHeight + 1).map(el => el.tagName + '.' + String(el.className).slice(0, 30));
    return {emptyPx: best * cell * cell, viewportPx: innerWidth * innerHeight, rootBottom: r.bottom, scrollers,
      hScroll: document.documentElement.scrollWidth > innerWidth + 1 || root.scrollWidth > root.clientWidth + 1};
  });
}

for (const [width, height] of [[1366, 768], [1673, 908], [1920, 1080]] as const) {
  test(`dashboard v2 at ${width}x${height}: one screen, no wasted space, nothing clipped`, async ({page}, info) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/dashboard');
    await expect(page.locator('main[data-phase]')).toBeVisible({timeout: 60_000});
    await expect(page.getByRole('button', {name: /^HDFCBANK/})).toBeVisible({timeout: 30_000});
    await expect(page.getByText('31 ▲ · 18 ▼').first()).toBeVisible();
    await page.addStyleTag({content: 'nextjs-portal { display: none !important; }'});   // dev-only error overlay
    await page.mouse.move(0, 0);
    await page.waitForTimeout(400);
    const shot = await page.screenshot();
    await info.attach(`dash-v2-${width}`, {body: shot, contentType: 'image/png'});
    if (process.env.DASH_SHOTS) {
      const fs = await import('node:fs');
      fs.mkdirSync(process.env.DASH_SHOTS, {recursive: true});
      fs.writeFileSync(`${process.env.DASH_SHOTS}/${process.env.DASH_TAG || 'after'}-${width}x${height}.png`, shot);
    }
    const facts = await layoutFacts(page);
    expect(facts.scrollers, 'no page-level vertical scroll').toEqual([]);
    expect(facts.hScroll, 'no horizontal scroll').toBe(false);
    expect(facts.emptyPx / facts.viewportPx, `largest empty region ${facts.emptyPx} px²`).toBeLessThanOrEqual(0.10);
    // B1: every index shows its day range, fully on screen (nothing clipped behind a horizontal scroller)
    const ranges = page.getByTestId('index-range');
    await expect(ranges).toHaveCount(4);
    for (let i = 0; i < 4; i++) await expect(ranges.nth(i)).toBeInViewport({ratio: 1});
    // the new visuals are on the first screen
    for (const id of ['breadth-bar', 'sector-bars', 'your-day-tiles', 'needs-chips']) await expect(page.getByTestId(id)).toBeInViewport();
  });
}

// T-618 visual regression: Dashboard on this fixture (fixed clock, every backend mocked).
for (const [width, height] of VISUAL_SIZES) {
  test(`visual: dashboard v2 at ${width}x${height}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/dashboard');
    await expect(page.getByRole('button', {name: /^HDFCBANK/})).toBeVisible({timeout: 30_000});
    await expect(page.getByText('31 ▲ · 18 ▼').first()).toBeVisible();
    await expectScreen(page, `dashboard-v2-${width}x${height}`);
  });
}


// T-835 (owner 16 Oct, live): Movers "vs open" always said UNAVAILABLE because the company quote endpoint dropped Kite's
// day open. With the open in the quotes, "vs open" ranks the companies by their move since the open. SIMULATED quotes,
// fixed mid-session clock.

test('T-835 movers vs open ranks by the day open', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.route('**/mia-backend/server/broker/kite/dashboard/quotes*', route => {   // registered last: wins over the t552 mock
    const url = new URL(route.request().url());
    const quotes = url.searchParams.getAll('symbols').map(instrument => {
      const symbol = instrument.replace('NSE:', '');
      const open = symbol === 'TCS' ? 900 : symbol === 'INFY' ? 1100 : 1000;   // TCS +11.1 %, INFY -9.1 %, the rest 0 %
      return {instrument, last_price: 1000, open, change_pct: 0.5, status: 'VALID', timestamp: AT};
    });
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({quotes})});
  });
  await page.goto('/dashboard');
  const card = page.getByRole('region', {name: 'Movers'});
  await card.getByRole('button', {name: 'vs open'}).click();
  await expect(card.getByTestId('movers-unavailable')).toHaveCount(0);
  const bars = card.getByTestId('movers-bars');
  await expect(bars).toBeVisible();
  await expect(bars).toContainText('TCS');
  await expect(bars).toContainText('INFY');
});


for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`dashboard content uses self-contained cards at ${width}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/dashboard');
    await expect(page.getByTestId('sector-bars').locator('li')).toHaveCount(Object.keys(SECTORS).length);
    for (const region of ['sec', 'mov']) {
      const card = page.locator(`[data-region="${region}"]`);
      await expect(card.getByTestId('card-freshness')).toContainText('0 s');
      await expect(card.getByRole('button', {name: region === 'sec' ? 'Why: Sectors' : 'About this card', exact: true})).toHaveAttribute('title', /.+/);
    }
    const widths = await page.evaluate(() => {
      const main = document.querySelector('main[data-layout="one-screen"]')!;
      return [...main.querySelectorAll('section[data-region]')].map(el => ({
        name: el.getAttribute('data-region'), ratio: el.getBoundingClientRect().width / main.clientWidth,
      }));
    });
    expect(widths.length).toBeGreaterThanOrEqual(4);
    for (const card of widths) expect(card.ratio, `${card.name} stays within two-thirds of the content width`).toBeLessThanOrEqual(.68);
  });
}


for (const [width, height] of [[1366, 768], [1536, 730], [1536, 864], [1673, 908], [1920, 1080]] as const) {
  test(`By sector keeps every group and company visible without scrolling at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/dashboard');
    const heat = page.getByTestId('heatmap');
    await expect(heat.getByRole('button')).toHaveCount(MEMBERS.length);
    for (const [sector, symbols] of Object.entries(SECTORS)) {
      const group = heat.locator('[data-sector]').filter({has: page.locator(`[title^="${sector}:"]`)});
      await expect(group).toHaveCount(1);
      const head = group.locator('[class*="sectorHead"]');
      await expect(head).toBeVisible();
      await expect(head).toBeInViewport({ratio: 1});
      expect(await group.getByRole('button').evaluateAll(buttons => buttons.map(el => el.querySelector('span')!.textContent).sort())).toEqual([...symbols].sort());
    }
    const clipping = await heat.evaluate(el => {
      const nodes = [el, ...el.querySelectorAll<HTMLElement>('[class*="sectorHead"], [class*="sectorHead"] > span, button, button > span')];
      return nodes.filter(node => node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1).map(node => node.textContent);
    });
    expect(clipping, 'sector labels, symbols and moves fit; the heatmap has no panel scroll').toEqual([]);
    for (const testid of ['sector-bars', 'movers-bars']) {
      const panel = page.getByTestId(testid);
      const box = await panel.evaluate(el => ({width: el.clientWidth, scrollWidth: el.scrollWidth, height: el.clientHeight, scrollHeight: el.scrollHeight}));
      expect(box.scrollWidth, `${testid} width ${box.width}`).toBeLessThanOrEqual(box.width + 1);
      expect(box.scrollHeight, `${testid} height ${box.height}`).toBeLessThanOrEqual(box.height + 1);
      for (const row of await panel.locator('li').all()) await expect(row).toBeInViewport({ratio: 1});
    }

    expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1 || document.documentElement.scrollHeight > innerHeight + 1)).toBe(false);
  });
}


for (const state of [
  {name: 'in session', at: AT, close: null},
  {name: 'after close', at: '2026-10-08T20:00:00+05:30', close: /index close 15:35/},
  {name: 'holiday', at: '2026-10-20T11:00:00+05:30', close: /last session close/},
]) {
  for (const width of [1366, 1673]) test(`plain dashboard Help and one session phrase: ${state.name} at ${width}`, async ({page}) => {
    await page.setViewportSize({width, height: width === 1366 ? 768 : 908});
    await page.clock.setFixedTime(new Date(state.at));
    await mockBackends(page);
    await page.route('**/api/shell/context', route => route.continue());
    await page.goto('/dashboard');
    const main = page.locator('main[data-layout="one-screen"]');
    // T-1399: the index price age and the session close are shown once, in the Market & status panel
    await expect(main.getByTestId('kite-age')).toHaveCount(0);
    await expect(main.getByTestId('phase-pill')).toHaveCount(0);
    await expect(main).not.toContainText(/\b[DT]-\d{3}\b/);
    if (state.close) await expect(main.getByText(state.close)).toHaveCount(0);
    await expect(main.getByRole('button', {name: /^Learn|^Tour$/})).toHaveCount(0);
    await main.getByRole('button', {name: 'Help', exact: true}).click();
    await main.getByRole('button', {name: 'Glossary', exact: true}).click();
    const glossary = main.getByRole('region', {name: 'Glossary', exact: true});
    await expect(glossary).toBeVisible();
    const bounds = await glossary.boundingBox();
    const content = await main.boundingBox();
    expect(bounds!.width).toBeLessThanOrEqual(content!.width * 2 / 3 + 1);
    await expect(glossary).not.toContainText(/\b[DT]-\d{3}\b/);
    await glossary.getByRole('button', {name: 'Close glossary'}).click();
    // T-1399: Learn and Tour moved from the footer strip to the header's ? menu; Learn explains the Market panel
    const menuButton = page.getByTestId('shell-header').locator('[data-control="menu"]');
    await menuButton.click();
    await page.getByRole('menuitemcheckbox', {name: 'Learn mode OFF'}).click();
    await expect(page.getByTestId('market-why')).toBeVisible();
    await page.getByRole('menuitemcheckbox', {name: 'Learn mode ON'}).click();
    await expect(page.getByTestId('market-why')).toHaveCount(0);
    await page.getByRole('menuitem', {name: 'Tour of the screen'}).click();
    await expect(page.getByRole('dialog', {name: 'Tour of the screen'})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog', {name: 'Tour of the screen'})).toHaveCount(0);
    await expect(main.locator('footer')).toContainText('Decision support only. MarketMind never places, modifies or cancels an order.');
    await expect(main.getByText('On a phone the heatmap, sectors and research are hidden; open on the PC.', {exact: true})).not.toBeVisible();
    await page.setViewportSize({width: 375, height: 812});
    await expect(main.getByText('On a phone the heatmap, sectors and research are hidden; open on the PC.', {exact: true})).toBeVisible();
  });
}

// T-1017 (owner 18 Oct): the index tiles carry the day's spot line, and picking another index keeps the companies map on
// screen (dimmed, 'Loading … companies') until the new list replaces it: the old page emptied it to a skeleton (flicker).
test('T-1017 index tiles show the day line and switching index never blanks the companies map', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  let release: () => void = () => {};
  const held = new Promise<void>(r => { release = r; });
  await page.route('**/mia-backend/server/broker/kite/dashboard/members*', async route => {
    if (new URL(route.request().url()).searchParams.get('symbol') === 'NIFTY BANK') await held;   // the new list is slow
    return route.fallback();
  });
  await page.goto('/dashboard');
  const sparks = page.locator('[data-testid="idx-spark"][data-state="line"]');
  await expect(sparks).toHaveCount(4, {timeout: 30_000});
  expect(Number(await sparks.first().getAttribute('data-points'))).toBe(30);
  const heat = page.locator('[data-region="heat"]');
  await expect(heat.locator('button').filter({hasText: 'RELIANCE'}).first()).toBeVisible();
  await page.locator('[data-region="idx"] button').filter({hasText: /BANK/}).first().click();
  await expect(page.getByTestId('heat-switching')).toContainText('Loading NIFTY BANK companies');
  await expect(heat.locator('button').filter({hasText: 'RELIANCE'}).first(), 'the current map stays while the next loads').toBeVisible();
  await expect(heat.getByRole('status', {name: 'Loading companies'})).toHaveCount(0);   // no skeleton
  release();
  await expect(heat.getByRole('heading', {name: 'NIFTY BANK companies'})).toBeVisible();
  await expect(page.getByTestId('heat-switching')).toHaveCount(0);
});
