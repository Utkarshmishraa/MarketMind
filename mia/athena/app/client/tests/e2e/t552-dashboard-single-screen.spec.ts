import {test, expect, type Page} from './support/test';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {BASE_URL} from './support/env';

// T-552 (user/client 9 Oct 15:45): Dashboard v2 fits one screen with no wasted space at 1366x768 and 1673x908 (the live
// machine), and still at 1920x1080. SIMULATED payloads only: every backend request is answered here (a catch-all refuses
// anything unmocked), so no live market data and no live personal P&L is read or captured. The clock is fixed to a
// trading-day session time so the run is deterministic. Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t552-dashboard-single-screen   (the gate: bash scripts/client-e2e.sh)
// DASH_V2_SHOTS=<dir> (and DASH_V2_TAG=before|after) also writes the screenshots.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const AT = '2026-10-08T11:41:58+05:30';   // Thursday 8 Oct 2026, a CAS-era trading day, mid-session
const SECTORS: Record<string, string[]> = {
  'Financial Services': ['HDFCBANK', 'ICICIBANK', 'SBIN', 'KOTAKBANK', 'AXISBANK', 'BAJFINANCE', 'BAJAJFINSV', 'SHRIRAMFIN', 'HDFCLIFE', 'SBILIFE', 'INDUSINDBK', 'JIOFIN'],
  'Information Technology': ['TCS', 'INFY', 'HCLTECH', 'WIPRO', 'TECHM', 'LTIM'],
  'Oil Gas & Consumable Fuels': ['RELIANCE', 'ONGC', 'BPCL', 'COALINDIA'],
  'Fast Moving Consumer Goods': ['HINDUNILVR', 'ITC', 'NESTLEIND', 'BRITANNIA', 'TATACONSUM'],
  'Automobile and Auto Components': ['MARUTI', 'TATAMOTORS', 'M&M', 'BAJAJ-AUTO', 'EICHERMOT', 'HEROMOTOCO'],
  'Healthcare': ['SUNPHARMA', 'CIPLA', 'DRREDDY', 'APOLLOHOSP'],
  'Metals & Mining': ['TATASTEEL', 'JSWSTEEL', 'HINDALCO', 'ADANIENT'],
  'Construction': ['LT'], 'Power': ['NTPC', 'POWERGRID'], 'Telecommunication': ['BHARTIARTL'],
  'Consumer Durables': ['TITAN', 'ASIANPAINT'], 'Construction Materials': ['ULTRACEMCO', 'GRASIM'], 'Services': ['ADANIPORTS'],
};
const MEMBERS = Object.entries(SECTORS).flatMap(([sector, symbols]) => symbols.map(symbol => ({symbol, name: `${symbol} Ltd. (fixture)`, sector, provider_symbol: `NSE:${symbol}`})));
const change = (symbol: string) => { let h = 0; for (const c of symbol) h = (h * 31 + c.charCodeAt(0)) % 997; return Number(((h / 997) * 6 - 3.1).toFixed(2)); };
const idx = (symbol: string, last: number, chg: number, pct: number, open: number, high: number, low: number, prev: number) =>
  ({symbol, name: symbol, last, change: chg, percent_change: pct, open, high, low, previous_close: prev, timestamp: AT});
const INDICES = {source: 'KITE_LIVE', orchestrator: {status: 'VALID', observed_at: AT}, indices: [
  idx('NIFTY', 25184.3, 104.7, 0.42, 25090, 25201, 25061, 25079.6),
  idx('BANKNIFTY', 56412.1, -101.6, -0.18, 56450, 56598.4, 56301.2, 56513.7),
  idx('FINNIFTY', 26655.4, 36.2, 0.14, 26610, 26702.9, 26590.1, 26619.2),
  idx('MIDCPNIFTY', 13562.75, -168.45, -1.23, 13707.35, 13754.8, 13527.75, 13731.2),
], vix: {current: 13.12, change: -0.28, percent_change: -2.09}, breadth: {advances: 31, declines: 18, ratio: 1.72, constituents_quoted: 49}};
const option = (id: string, price: number, ask: number) => ({event_id: id, segment: 'FNO', payload: {price, contract: {display_name: `${id} 1420 CE (fixture)`}},
  liquidity: {ask, as_of: AT}, risk_gate: {checks: [{name: 'premium_chase', limit: 10, status: 'PASS'}]}});
const MONITOR = {as_of: AT, counts: {queue: 3, active: 1, waiting: 2},
  queue: {items: [option('RELIANCE', 31.2, 30.1), option('HDFCBANK', 10, 11.28), option('SBIN', 5, 5)]},
  alerts: [{event_id: 'a1', tier: 'critical', name: 'BANKNIFTY 56500 PE (fixture)'}, {event_id: 'a3', tier: 'info'}],
  active: [{display_name: 'NIFTY 25200 CE (fixture)', stop: 80, current_stop: 85, closing: false}],
  closed_today: {day: {trades: 2, closed_net: -331.96, closed_gross: -200, costs: 131.96, unrealised: 356.75, open_legs: 1}, items: [
    {id: 'DASH-C1', gross_since_entry: -500, gross_since_entry_basis: 'FIFO fills, before charges', charges_since_entry: 100,
      charges_since_entry_basis: 'costs.yaml', net_since_entry: -600, net_since_entry_basis: 'gross − charges',
      pnl_today: -500, pnl_today_basis: 'exit-day FIFO fills', charges_today: 100, charges_today_basis: 'today orders', net_today: -600, net_today_basis: 'gross − charges'},
    {id: 'DASH-C2', gross_since_entry: 300, gross_since_entry_basis: 'FIFO fills, before charges', charges_since_entry: 31.96,
      charges_since_entry_basis: 'costs.yaml', net_since_entry: 268.04, net_since_entry_basis: 'gross − charges',
      pnl_today: 300, pnl_today_basis: 'exit-day FIFO fills', charges_today: 31.96, charges_today_basis: 'today orders', net_today: 268.04, net_today_basis: 'gross − charges'},
  ]}};

export async function mockBackends(page: Page, monitor = MONITOR) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {   // refuse everything not mocked below (registered first, so specific routes win)
    const u = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && !u.pathname.startsWith('/api/')) return route.continue();
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/athena/broker/kite/dashboard/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/indices')) return route.fulfill(json({indices: ['NIFTY 50', 'NIFTY BANK', 'NIFTY NEXT 50', 'NIFTY 100'].map(s => ({symbol: s, provider_symbol: `NSE:${s}`, has_members: true}))}));
    if (url.pathname.endsWith('/members')) return route.fulfill(json({status: 'AVAILABLE', source: 'fixture', members: MEMBERS}));
    return route.fulfill(json({quotes: url.searchParams.getAll('symbols').map(instrument => {
      const symbol = instrument.replace('NSE:', '');
      return {instrument, last_price: 1000 + symbol.length * 137, change_pct: change(symbol), status: symbol === 'WIPRO' ? 'STALE' : 'VALID', timestamp: AT};
    })}));
  });
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json(INDICES)));
  // T-1017: the day line of each index tile (fixture 5-minute closes, deterministic)
  await page.route('**/mia-backend/athena/zerodha/candles/history*', route => {
    const sym = new URL(route.request().url()).searchParams.get('symbol') || '';
    const row = INDICES.indices.find(r => r.symbol === sym);
    const base = row ? row.previous_close : 100, end = row ? row.last : 100;
    return route.fulfill(json({candles: Array.from({length: 30}, (_, i) => ({time: 1759896000 + i * 300,
      close: Number((base + (end - base) * (i / 29) + Math.sin(i / 3) * (Math.abs(end - base) * 0.2)).toFixed(2))}))}));
  });
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => route.fulfill(json(monitor)));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json({daily_budget_rupees: null, one_r: null, confirmed: false, equity: 300000, live_cash: 152340.5})));   // T-882 facts-only shape
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({daily_budget: null, one_r: null, used: 2210.4, open_risk: 2210.4, used_pct: null})));   // T-882 facts-only shape
  // The persistent shell starts its own status polls on holiday routes too; keep every request mocked.
  await page.route('**/mia-backend/orchestrator/api/orchestrator/session/mode*', route => route.fulfill(json({mode: 'SHADOW', session: 'HOLIDAY', trading_day: false, calendar_verified: true, label: 'HOLIDAY', schedule: {verified: true, new_alerts_allowed: false}})));
  await page.route('**/mia-backend/athena/broker/kite/status*', route => route.fulfill(json({connected: true, hasCredentials: true, tokenExpired: false, tokenUnverified: false})));
  await page.route('**/api/data-sources*', route => route.fulfill(json({selection: {market_data: 'KITE'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/settings-overview*', route => route.fulfill(json({settings: []})));
  await page.route('**/mia-backend/athena/session/today*', route => route.fulfill(json({checks: [
    {name: 'Zerodha session', status: 'PASS'}, {name: 'Services', status: 'PASS'}, {name: 'Market data', status: 'PASS'},
    {name: 'Orchestrator', status: 'PASS'}, {name: 'Tracker sync', status: 'PASS'}, {name: 'Alerts', status: 'WARN'}]})));
}

// T-621: exercise dense, realistic money values and long sector labels against the same mocked sources at each audited width.
for (const [width, height] of [[1280, 720], [1366, 768], [1536, 730], [1536, 864], [1673, 908]] as const) {
  test(`T-621 dashboard money and sector labels fit at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    const longValues = {...MONITOR, closed_today: {day: {trades: 278, closed_net: -123456789.12, unrealised: 98765432.1, open_legs: 45}}};
    await mockBackends(page, longValues);
    await page.goto('/dashboard?dash=v2');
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
  await page.goto('/dashboard?dash=v2');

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

  await page.goto('/dashboard?dash=v2');
  const main = page.locator('main[data-phase]');
  await expect(main).toContainText('pre-open · as of 09:09:30 · 30 s');
  await expect(main).toContainText('0.002%');
  await expect(main).toContainText('Indicative pre-open');
  await expect(main).not.toContainText('last session close · Wed 07 Oct');
  await expect(main).toContainText(/L\s+—\s*H\s+—/);
});

test('T-533 dashboard index labels and ranges remain readable at desktop widths', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);

  for (const [width, height] of [[1366, 768], [1920, 1080]] as const) {
    await page.setViewportSize({width, height});
    await page.goto('/dashboard?dash=v2');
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

  // Every index response waits for the release, not only the first request: the shell strip asks the same endpoint, and
  // since the dashboard renders after mount (no clock-derived server HTML) the shell's request is no longer second.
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

  await page.goto('/dashboard?dash=v2');
  await expect(page.getByRole('status', {name: 'Loading indices'})).toBeVisible();
  const skeletons = page.locator('main[data-phase] [class*="idxTileSkeleton"]:not([class*="Group"])');
  await expect(skeletons).toHaveCount(4);
  const skeletonSizes = await skeletons.evaluateAll(items => items.map(item => {
    const box = item.getBoundingClientRect();
    return {width: box.width, height: box.height};
  }));

  releaseIndices();
  const nifty = page.getByRole('button', {name: /^NIFTY 50/});
  const bank = page.getByRole('button', {name: /^NIFTY BANK/});
  const niftyValue = nifty.locator('[class*="idxLast"]');
  const bankValue = bank.locator('[class*="idxLast"]');
  await expect(niftyValue).toBeVisible({timeout: 30_000});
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
      if (tick) w.__ticks.push(`${el.closest('button')?.getAttribute('aria-label') || el.closest('button')?.textContent || ''}|${tick}`);
    })).observe(document.querySelector('main[data-phase]')!, {subtree: true, attributes: true, attributeFilter: ['data-tick']});
  });
  const requestsBeforeChange = indexRequests;
  changed = true;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await expect.poll(() => indexRequests, {timeout: 10_000}).toBeGreaterThan(requestsBeforeChange);
  // 16 Oct: 10/10 alone, but twice red in the parallel release gate (the refetch landed, the re-render came after the
  // 5 s default); the same 10 s budget as the request poll above, same content asserted
  await expect(niftyValue).toContainText('25,185.3', {timeout: 10_000});
  const ticks = () => page.evaluate(() => (window as unknown as {__ticks: string[]}).__ticks);
  await expect.poll(async () => (await ticks()).filter(t => /^NIFTY 50/.test(t)), {timeout: 5_000}).toEqual([expect.stringMatching(/\|up$/)]);
  expect((await ticks()).filter(t => /^NIFTY BANK/.test(t))).toEqual([]);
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
    await page.goto('/dashboard?dash=v2');
    await expect(page.locator('main[data-phase]')).toBeVisible({timeout: 60_000});
    await expect(page.getByRole('button', {name: /^HDFCBANK/})).toBeVisible({timeout: 30_000});
    await expect(page.getByText('31 ▲ · 18 ▼').first()).toBeVisible();
    await page.addStyleTag({content: 'nextjs-portal { display: none !important; }'});   // dev-only error overlay
    await page.mouse.move(0, 0);
    await page.waitForTimeout(400);
    const shot = await page.screenshot();
    await info.attach(`dash-v2-${width}`, {body: shot, contentType: 'image/png'});
    if (process.env.DASH_V2_SHOTS) {
      const fs = await import('node:fs');
      fs.mkdirSync(process.env.DASH_V2_SHOTS, {recursive: true});
      fs.writeFileSync(`${process.env.DASH_V2_SHOTS}/${process.env.DASH_V2_TAG || 'after'}-${width}x${height}.png`, shot);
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

// T-618 visual regression: Dashboard v2 on this fixture (fixed clock, every backend mocked).
for (const [width, height] of VISUAL_SIZES) {
  test(`visual: dashboard v2 at ${width}x${height}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/dashboard?dash=v2');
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
  await page.route('**/mia-backend/athena/broker/kite/dashboard/quotes*', route => {   // registered last: wins over the t552 mock
    const url = new URL(route.request().url());
    const quotes = url.searchParams.getAll('symbols').map(instrument => {
      const symbol = instrument.replace('NSE:', '');
      const open = symbol === 'TCS' ? 900 : symbol === 'INFY' ? 1100 : 1000;   // TCS +11.1 %, INFY -9.1 %, the rest 0 %
      return {instrument, last_price: 1000, open, change_pct: 0.5, status: 'VALID', timestamp: AT};
    });
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({quotes})});
  });
  await page.goto('/dashboard?dash=v2');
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
    await page.goto('/dashboard?dash=v2');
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
    await page.goto('/dashboard?dash=v2');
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
    const diagnostics: string[] = [];
    page.on('pageerror', error => diagnostics.push(error.stack || error.message));
    page.on('console', async message => {
      if (message.type() !== 'error') return;
      const location = message.location();
      const args = await Promise.all(message.args().map(arg => arg.evaluate(value =>
        value instanceof Error ? `${value.name}: ${value.message}\n${value.stack || ''}` : typeof value === 'string' ? value : JSON.stringify(value)
      ).catch(() => '')));
      diagnostics.push(`console: ${message.text()} @ ${location.url}:${location.lineNumber}:${location.columnNumber}\n${args.join('\n')}`);
    });
    page.on('response', response => { if (response.status() >= 500) diagnostics.push(`http ${response.status()}: ${response.url()}`); });
    await mockBackends(page);
    await page.route('**/api/shell/context', route => route.continue());
    await page.goto('/dashboard');
    const main = page.locator('main[data-layout="one-screen"]');
    await expect(main.getByTestId('kite-age'), `Dashboard body: ${await page.locator('body').innerText()}\nDiagnostics: ${diagnostics.join('\n')}`).toContainText('Kite indices');
    await expect(main.getByTestId('phase-pill')).toHaveCount(0);
    await expect(main).not.toContainText(/\b[DT]-\d{3}\b/);
    if (state.close) await expect(main.getByText(state.close)).toHaveCount(1);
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
    const strip = page.getByTestId('shell-strip');
    await strip.getByRole('button', {name: 'Learn OFF', exact: true}).click();
    await expect(page.getByRole('list', {name: 'Learn: what the strip says'})).toBeVisible();
    await strip.getByRole('button', {name: 'Learn ON', exact: true}).click();
    await expect(page.getByRole('list', {name: 'Learn: what the strip says'})).toHaveCount(0);
    await strip.getByRole('button', {name: 'Tour', exact: true}).click();
    await expect(page.getByRole('list', {name: 'Tour of the status strip'})).toBeVisible();
    await strip.getByRole('button', {name: 'Tour', exact: true}).click();
    await expect(page.getByRole('list', {name: 'Tour of the status strip'})).toHaveCount(0);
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
  await page.route('**/mia-backend/athena/broker/kite/dashboard/members*', async route => {
    if (new URL(route.request().url()).searchParams.get('symbol') === 'NIFTY BANK') await held;   // the new list is slow
    return route.fallback();
  });
  await page.goto('/dashboard?dash=v2');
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
