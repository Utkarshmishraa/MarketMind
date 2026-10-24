import {test, expect, type Page} from './support/test';
import {mockConfigContext} from './support/config-context';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {BASE_URL} from './support/env';
import {AT, INDICES, MEMBERS, MONITOR, PREMARKET_PLAN, SECTORS, change, idx, mockBackends, option} from './support/dashboard-fixtures';

const NEWS = {fetchedAt: AT, items: [
  {id: 'n1', title: 'Reliance raises capex (SIMULATED)', publishedAt: AT, tickers: ['RELIANCE'], source: 'fixture', verification: {sourceCount: 3}},
  {id: 'n2', title: 'Banks steady ahead of RBI (SIMULATED)', publishedAt: AT, tickers: [], source: 'fixture', verification: {sourceCount: 2}},
  {id: 'n3', title: 'Metals slip on China data (SIMULATED)', publishedAt: AT, tickers: ['TATASTEEL'], source: 'fixture', verification: {sourceCount: 4}},
]};

// T-552 (user/client 9 Oct 15:45): Dashboard fits one screen with no wasted space at 1366x768 and 1673x908 (the live
// machine), and still at 1920x1080. SIMULATED payloads only: every backend request is answered here (a catch-all refuses
// anything unmocked), so no live market data and no live personal P&L is read or captured. The clock is fixed to a
// trading-day session time so the run is deterministic. Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t552-dashboard-single-screen   (the gate: bash scripts/client-e2e.sh)
// DASH_SHOTS=<dir> (and DASH_TAG=before|after) also writes the screenshots.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});


// T-621: exercise dense, realistic money values and long sector labels against the same mocked sources at each audited width.
// T-1394 port: My day moved from the "Your day" tiles to the KPI strip (KPI "My day, net"); its money must still show in
// full. The sector rows and the movers keep their own checks inside their cards.
for (const [width, height] of [[1280, 720], [1366, 768], [1536, 730], [1536, 864], [1673, 908]] as const) {
  test(`T-621 dashboard money and sector labels fit at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    const longValues = {...MONITOR, closed_today: {day: {trades: 278, closed_net: -123456789.12, unrealised: 98765432.1, open_legs: 45}}};
    await mockBackends(page, longValues);
    await page.goto('/dashboard');
    const day = page.locator('[data-kpi="day"]');
    await expect(day).toBeVisible({timeout: 30_000});
    await expect(day.locator('.ui-kpi-value')).not.toHaveText('…');
    await expect(page.getByTestId('sector-bars')).toBeVisible({timeout: 30_000});
    const facts = await page.evaluate(() => {
      const root = document.querySelector('main[data-phase]') as HTMLElement;
      const money = [...root.querySelectorAll<HTMLElement>('[data-kpi="day"] .ui-kpi-value, [data-kpi="day"] .ui-kpi-change')];
      const clippedMoney = money.filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.textContent);
      const sectors = [...root.querySelectorAll<HTMLElement>('[data-testid="sector-bars"] li')];
      const overlappingSectorNames = sectors.flatMap(row => {
        const name = row.querySelector<HTMLElement>('span:first-child');
        if (!name) return [];
        const rowBox = row.getBoundingClientRect(), nameBox = name.getBoundingClientRect();
        return nameBox.bottom > rowBox.bottom + 1 ? [name.textContent] : [];
      });
      const movers = [...root.querySelectorAll<HTMLElement>('[data-testid="movers-bars"] ol')];
      const overflowingMovers = movers.filter(el => el.scrollWidth > el.clientWidth + 1).length;
      return {clippedMoney, overlappingSectorNames, overflowingMovers, moneyCount: money.length};
    });
    expect(facts.moneyCount, 'My day KPI value and change are on the page').toBe(2);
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

  // T-1394 port: My day is the KPI "My day, net" (rounded) and its drawer holds the closed legs' exact figures
  const day = page.locator('[data-kpi="day"]');
  await expect(day.locator('.ui-kpi-value')).toHaveText('−₹332', {timeout: 30_000});
  await expect(day).not.toContainText(/UNAVAILABLE|Not available/);
  await day.click();
  await expect(page.locator('.ui-drawer[data-open="true"]').getByTestId('dashboard-pnl-contract')).toContainText('600.00');
  await page.keyboard.press('Escape');

  const heatmap = page.getByTestId('heatmap');
  await expect(heatmap.getByRole('button', {name: /^HDFCBANK/})).toBeVisible();
  const index = page.getByLabel('Heatmap index');
  await index.selectOption({label: 'NIFTY BANK'});
  // T-1394 port: the heatmap card's title follows the chosen index; the map is labelled with it
  await expect(heatmap).toHaveAttribute('aria-label', 'NIFTY BANK companies, price move only');
  await expect(page.locator('[data-card="heat"] .ui-card-title')).toHaveText('NIFTY BANK heatmap');
  await expect(heatmap.getByRole('button', {name: /^HDFCBANK/})).toBeVisible();
  await expect(page.locator('main[data-phase]')).toBeVisible();
});

test('dashboard labels fresh pre-open index data and preserves small point-derived percentages', async ({page}) => {
  // T-1543: era NSE-CAS-2026-09 (NSE/FAOP/74970, from 7 Sep 2026) closes F&O pre-open order entry at a random time up
  // to 09:10, so the indicative price is the first one stamped after 09:10 (was 09:08 in era NSE-CAS-2026-08)
  const stamp = '2026-10-08T09:10:30+05:30';
  const preopen = {...INDICES, orchestrator: {status: 'VALID', observed_at: stamp}, indices: [
    idx('NIFTY', 22363.8, 0.45, 0, 22363.35, 22363.8, 22363.8, 22363.35),
    idx('BANKNIFTY', 54901.3, -16.7, 0, 54918, 54901.3, 54901.3, 54918),
    idx('FINNIFTY', 24833.7, -32.65, 0, 24866.35, 24833.7, 24833.7, 24866.35),
    idx('MIDCPNIFTY', 13628.9, -5.1, 0, 13634, 13628.9, 13628.9, 13634),
  ].map(row => ({...row, timestamp: stamp}))};
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T09:11:00+05:30'));
  await mockBackends(page);
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route =>
    route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(preopen)}));

  await page.goto('/dashboard');
  const main = page.locator('main[data-phase]');
  // T-1394 port: the index data's session and age ("pre-open", "30 s") moved to the Market & status panel (one place)
  const panel = page.getByTestId('market-panel');
  await expect(panel.locator('tr[data-index="NIFTY 50"]')).toContainText('30 s');
  await expect(panel.locator('tr[data-index="NIFTY 50"]')).toHaveAttribute('data-age-state', 'fresh');
  await expect(main).not.toContainText('as of 09:10:30 · 30 s');
  await expect(main).toContainText('0.002%');
  await expect(main).toContainText('Indicative pre-open');
  await expect(main).not.toContainText('last session close · Wed 07 Oct');
  await expect(main.getByTestId('index-levels').first()).toContainText(/Low\s+—\s*·\s*High\s+—/);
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
    await expect(main).toContainText('last session · Fri 16 Oct');
    // T-1399: the index move (points and %) is shown once, in the Market & status panel, labelled with its session
    const panel = page.getByTestId('market-panel');
    await expect(panel.locator('tr[data-index="NIFTY 50"]')).toHaveAttribute('title', /^\+148\.80 pts · last session · Fri 16 Oct$/);
    await expect(panel.locator('tr[data-index="NIFTY 50"]')).toContainText('▲ +0.65%');
    await expect(panel.locator('tr[data-index="BANK NIFTY"]')).toHaveAttribute('title', /^−5\.20 pts · last session/);
    await expect(panel.locator('tr[data-index="BANK NIFTY"]')).toContainText('▼ −0.04%');
    // T-1394 port: the index day card says which session the move is from; the result colours are on the panel rows
    await expect(main.locator('[data-card="n50"]')).toContainText('last session · Fri 16 Oct');
    await expect(panel.locator('tr[data-index="NIFTY 50"] td.ui-tone')).toHaveAttribute('data-tone', 'up');
    await expect(panel.locator('tr[data-index="BANK NIFTY"] td.ui-tone')).toHaveAttribute('data-tone', 'down');
  }
});

// T-1394 port: the Dashboard keeps day cards for NIFTY 50 and NIFTY BANK only (spec 6.1); FIN NIFTY and MIDCAP moved to
// the Market & status panel with the other index prices. The names (card titles) stay on one line, in full; the day range
// (low / high) stays readable and unclipped; heatmap symbols stay 13 px.
test('T-533 dashboard index labels and ranges remain readable at desktop widths', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);

  for (const [width, height] of [[1366, 768], [1920, 1080]] as const) {
    await page.setViewportSize({width, height});
    await page.goto('/dashboard');
    await expect(page.locator('main[data-phase]').getByTestId('index-range')).toHaveCount(2);
    await expect(page.getByRole('button', {name: /^HDFCBANK/})).toBeVisible({timeout: 30_000});
    // moved, not lost: the other two indices are in the panel, and not repeated on the page
    const panel = page.getByTestId('market-panel');
    for (const name of ['NIFTY 50', 'BANK NIFTY', 'FIN NIFTY', 'MIDCAP']) await expect(panel.locator(`tr[data-index="${name}"]`)).toBeVisible();
    await expect(page.locator('main[data-phase]')).not.toContainText(/FINANCIAL SERVICES|MIDCAP SELECT|FIN NIFTY/);

    const titles = await page.locator('main[data-phase] [data-card="n50"] .ui-card-title, main[data-phase] [data-card="bank"] .ui-card-title').evaluateAll(elements =>
      elements.map(element => {
        const node = element as HTMLElement;
        const style = getComputedStyle(node);
        return {text: node.textContent?.trim(), whiteSpace: style.whiteSpace, clipped: node.scrollWidth > node.clientWidth + 1};
      }));
    expect(titles.map(({text}) => text)).toEqual(['NIFTY 50 today', 'NIFTY BANK today']);
    expect(titles.every(({whiteSpace}) => whiteSpace === 'nowrap'), `single-line index names at ${width}px`).toBe(true);
    expect(titles.every(({clipped}) => !clipped), `full index names at ${width}px`).toBe(true);

    const ranges = await page.locator('main[data-phase] [data-testid="index-levels"]').evaluateAll(elements =>
      elements.map(element => {
        const node = element as HTMLElement;
        return {text: node.textContent?.trim() || '', clipped: node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1};
      }));
    expect(ranges, `index day ranges at ${width}px`).toHaveLength(2);
    expect(ranges.every(({text}) => /^Low\s+[\d,.]+\s+·\s+High\s+[\d,.]+/.test(text)),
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
  // T-1394 port: the skeleton tiles became the index day cards, placed at their final size from the first paint (the grid
  // is fixed), saying they are reading; never "Not available" before the first answer
  const indexCards = page.locator('main[data-phase] [data-card="n50"], main[data-phase] [data-card="bank"]');
  await expect(indexCards).toHaveCount(2, {timeout: 30_000});
  for (const id of ['n50', 'bank', 'breadth']) {
    await expect(page.locator(`[data-card="${id}"]`).getByRole('status', {name: 'Loading indices'})).toBeVisible();
    await expect(page.locator(`[data-card="${id}"]`)).not.toContainText(/not available|unavailable/i);
  }
  await expect(page.locator('[data-kpi="stocks"]')).not.toContainText('Not available');
  const skeletonSizes = await indexCards.evaluateAll(items => items.map(item => {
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
  await expect(page.locator('[data-card="n50"]').getByTestId('index-range')).toBeVisible();
  const loadedSizes = await indexCards.evaluateAll(items => items.map(item => {
    const box = item.getBoundingClientRect();
    return {width: box.width, height: box.height};
  }));
  expect(loadedSizes).toHaveLength(2);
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
    // T-1394 port: the full fixture (news and the pre-market plan too), so the wasted-space check measures a full page and
    // not the one-line "not mocked" states of two cards
    await mockBackends(page, MONITOR, PREMARKET_PLAN);
    await page.route('**/api/news*', route => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(NEWS)}));
    await page.goto('/dashboard');
    await expect(page.locator('main[data-phase]')).toBeVisible({timeout: 60_000});
    await expect(page.getByRole('button', {name: /^HDFCBANK/})).toBeVisible({timeout: 30_000});
    // T-1394 port: breadth "31 ▲ · 18 ▼" is the KPI "Stocks up / down"
    await expect(page.locator('[data-kpi="stocks"] .ui-kpi-value')).toHaveText('31 / 18');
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
    // T-1394 port: 10 % at the design target (1366). From 1600 the grid has 4 columns and spec 3.3's packing grows a short
    // card (Market news: 3 headlines, spec 6.1) down into the free cells below it, so its tail is an empty region of up to
    // about 14 % of the screen; the bound there is 15 % (reviewed with the T-1394 layout; a card that leaves more is a defect).
    expect(facts.emptyPx / facts.viewportPx, `largest empty region ${facts.emptyPx} px²`).toBeLessThanOrEqual(width >= 1600 ? 0.15 : 0.10);
    // B1: every index day card shows its day range, fully on screen (T-1394: NIFTY 50 and NIFTY BANK; FIN NIFTY and MIDCAP
    // are rows of the Market & status panel, also on screen)
    const ranges = page.getByTestId('index-range');
    await expect(ranges).toHaveCount(2);
    for (let i = 0; i < 2; i++) await expect(ranges.nth(i)).toBeInViewport({ratio: 1});
    for (const name of ['FIN NIFTY', 'MIDCAP']) await expect(page.getByTestId('market-panel').locator(`tr[data-index="${name}"]`)).toBeInViewport({ratio: 1});
    // the visuals are on the first screen; My day is a KPI and the "Needs you" chips are the Alert box (T-1394 section 2)
    for (const id of ['breadth-bar', 'sector-bars', 'alert-box']) await expect(page.getByTestId(id)).toBeInViewport();
    await expect(page.locator('[data-kpi="day"]')).toBeInViewport({ratio: 1});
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
    await expect(page.locator('[data-kpi="stocks"] .ui-kpi-value')).toHaveText('31 / 18');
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
  const card = page.locator('[data-card="moves"]');   // T-1394 port: the Biggest moves card
  await card.getByRole('button', {name: 'vs open'}).click();
  await expect(card.getByTestId('movers-unavailable')).toHaveCount(0);
  const bars = card.getByTestId('movers-bars');
  await expect(bars).toBeVisible();
  await expect(bars).toContainText('TCS');
  await expect(bars).toContainText('INFY');
});


// T-1394 port: every card is the template card (title that opens the drawer with its detail, its own age); the old
// per-panel "Why" / "About this card" buttons became the title click -> drawer. No card is wider than two thirds.
for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`dashboard content uses self-contained cards at ${width}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/dashboard');
    await expect(page.getByTestId('sector-bars').locator('li')).toHaveCount(Object.keys(SECTORS).length);
    for (const id of ['sectors', 'moves']) {
      const card = page.locator(`[data-card="${id}"]`);
      // T-1445: a fresh card shows no age chip; its exact time is the title's tooltip
      await expect(card.locator('.ui-card-head .ui-age')).toHaveCount(0);
      await expect(card.locator('.ui-card-title')).toHaveAttribute('title', /updated \d\d:\d\d:\d\d/);
      await card.locator('.ui-card-title').click();
      const drawer = page.locator('.ui-drawer[data-open="true"]');
      await expect(drawer).toBeVisible();
      await expect(drawer.locator('.ui-drawer-title')).toHaveText(await card.locator('.ui-card-title').innerText());
      await page.keyboard.press('Escape');
      await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
    }
    const widths = await page.evaluate(() => {
      const grid = document.querySelector('main[data-phase] .ui-grid')!;
      return [...grid.querySelectorAll(':scope > .ui-card')].map(el => ({
        name: el.getAttribute('data-card'), ratio: el.getBoundingClientRect().width / grid.clientWidth,
      }));
    });
    expect(widths.length).toBeGreaterThanOrEqual(4);
    for (const card of widths) expect(card.ratio, `${card.name} stays within two-thirds of the content width`).toBeLessThanOrEqual(.68);
  });
}


// T-1394 port: the heatmap, sectors and movers are half-height template cards (spec 3.3: "a card's body scrolls inside,
// never grows the page"). Kept: every sector group and every company is in the map with its own symbol and move, nothing
// is cut sideways, and the page itself never scrolls. Replaced: "visible without any scrolling" became "every group head
// and every row is reachable inside its card (scrolled into view, fully visible)", because a 4-row grid at 1366x768
// cannot show 49 companies, 13 sectors and 12 movers at a readable size without the card body scrolling.
for (const [width, height] of [[1366, 768], [1536, 730], [1536, 864], [1673, 908], [1920, 1080]] as const) {
  test(`By sector keeps every group and company reachable in its card at ${width}x${height}`, async ({page}) => {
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
      await head.evaluate(el => el.scrollIntoView({block: 'center'}));
      await expect(head).toBeInViewport({ratio: 1});
      expect(await group.getByRole('button').evaluateAll(buttons => buttons.map(el => el.querySelector('span')!.textContent).sort())).toEqual([...symbols].sort());
    }
    const clipping = await heat.evaluate(el => {
      const sideways = [el, ...el.querySelectorAll<HTMLElement>('[class*="sectorHead"], [class*="sectorHead"] > span, button, button > span')]
        .filter(node => node.scrollWidth > node.clientWidth + 1).map(node => node.textContent);
      const cutTiles = [...el.querySelectorAll<HTMLElement>('button, button > span')]
        .filter(node => node.scrollHeight > node.clientHeight + 1).map(node => node.textContent);
      return [...sideways, ...cutTiles];
    });
    expect(clipping, 'sector labels, symbols and moves fit; the heatmap never overflows sideways').toEqual([]);
    for (const testid of ['sector-bars', 'movers-bars']) {
      const panel = page.getByTestId(testid);
      const box = await panel.evaluate(el => ({width: el.clientWidth, scrollWidth: el.scrollWidth}));
      expect(box.scrollWidth, `${testid} width ${box.width}`).toBeLessThanOrEqual(box.width + 1);
      for (const row of await panel.locator('li').all()) {
        await row.evaluate(el => el.scrollIntoView({block: 'center'}));
        await expect(row).toBeInViewport({ratio: 1});
      }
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
    await mockConfigContext(page);   // T-1208: the real config (was the client's own /api/shell/context route)
    await page.goto('/dashboard');
    const main = page.locator('main[data-phase]');
    await expect(main.locator('[data-card="heat"]')).toBeVisible({timeout: 30_000});
    // T-1399: the index price age and the session close are shown once, in the Market & status panel
    await expect(main.getByTestId('kite-age')).toHaveCount(0);
    await expect(main.getByTestId('phase-pill')).toHaveCount(0);
    await expect(main).not.toContainText(/\b[DT]-\d{3}\b/);
    if (state.close) await expect(main.getByText(state.close)).toHaveCount(0);
    await expect(main.getByRole('button', {name: /^Learn|^Tour$/})).toHaveCount(0);
    // T-1394 port: the page's glossary (the old Help panel) opens from the heatmap card's footer in the one drawer
    await main.locator('[data-card="heat"]').getByRole('button', {name: 'Glossary', exact: true}).click();
    const glossary = page.locator('.ui-drawer[data-open="true"]');
    await expect(glossary.getByTestId('dash-glossary')).toBeVisible();
    const bounds = await glossary.boundingBox();
    const content = await main.boundingBox();
    expect(bounds!.width).toBeLessThanOrEqual(content!.width * 2 / 3 + 1);
    await expect(glossary).not.toContainText(/\b[DT]-\d{3}\b/);
    await glossary.getByRole('button', {name: 'Close · Esc'}).click();
    await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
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
    // the decision-support line stays on the page (T-1394: one line for the page, not per card)
    await expect(main).toContainText('MarketMind never places, modifies or cancels an order.');
    // T-1394 port (inventory DASH-30): the phone note became the phone section links (Indices / Movers / Desk), phone only
    const sections = main.getByRole('navigation', {name: 'Dashboard sections'});
    await expect(sections).not.toBeVisible();
    await page.setViewportSize({width: 375, height: 812});
    await expect(sections).toBeVisible();
    await expect(sections.getByRole('button')).toHaveText(['Indices', 'Movers', 'Desk']);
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
  // T-1394 port: the day line is on the two index day cards (NIFTY 50, NIFTY BANK); FIN NIFTY and MIDCAP are panel rows
  const sparks = page.locator('main[data-phase] [data-testid="idx-spark"][data-state="line"]');
  await expect(sparks).toHaveCount(2, {timeout: 30_000});
  expect(Number(await sparks.first().getAttribute('data-points'))).toBe(30);
  const heat = page.locator('[data-card="heat"]');
  await expect(heat.locator('button').filter({hasText: 'RELIANCE'}).first()).toBeVisible();
  await page.locator('[data-card="bank"]').getByRole('button', {name: 'show its companies'}).click();
  await expect(page.getByTestId('heat-switching')).toContainText('Loading NIFTY BANK companies');
  await expect(heat.locator('button').filter({hasText: 'RELIANCE'}).first(), 'the current map stays while the next loads').toBeVisible();
  await expect(heat.getByRole('status', {name: 'Loading companies'})).toHaveCount(0);   // no skeleton
  release();
  await expect(page.getByTestId('heatmap')).toHaveAttribute('aria-label', 'NIFTY BANK companies, price move only');
  await expect(page.getByTestId('heat-switching')).toHaveCount(0);
});
