import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

// T-532 (T-529 audit V1/V2/V3): Personal trades v2 at 1366x768 and 1920x1080 with SIMULATED Tracker payloads only.
// Every backend request is answered here (a catch-all refuses anything unmocked), so no live personal P&L is read or
// captured. Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test personal-trades-v2-layout   (the gate: bash scripts/client-e2e.sh)
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const istDay = (d: Date) => new Date(d.getTime() + 330 * 60_000).toISOString().slice(0, 10);
// T-807: fixture dates and browser Date share one instant, independent of worker start/duration.
const now = new Date('2026-10-15T10:05:00+05:30');
const today = istDay(now);
const at = (hms: string, day = today) => new Date(`${day}T${hms}+05:30`).toISOString();
const daysAgo = (n: number) => istDay(new Date(now.getTime() - n * 86_400_000));

const OPEN_LEVELS = {
  id: 'O1', status: 'OPEN', tradingsymbol: 'NIFTY26O1322550PE', display_name: 'NIFTY 13th w OCT 22550 PE', underlying: 'NIFTY', option_type: 'PE',
  kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lots: 1, lot_size: 65, max_quantity: 65, avg_price: 150.4,
  ltp: 152.6, pnl: 143, unrealised: 143, gross_since_entry: 143, gross_since_entry_basis: 'Kite mark × quantity', gross_since_entry_reason: null,
  realised: 0, pnl_pct: 1.46, opened_at: at('09:51:00'),
  underlying_ltp: 22550.25, underlying_as_of: new Date(now.getTime() - 75_000).toISOString(), underlying_source: 'SIGNAL_ENGINE',
  levels: {status: 'AVAILABLE', stop: 138.2, targets: [162.5, 171.0, 184.25], underlying_invalidation: 22710, method: 'atr', config_version: 'levels-v3'},
  risk_now: {stop: 138.2, stop_source: 'MIA_RULE', risk_at_stop: 845.2, risk_at_stop_r: 0.14, r_multiple_now: 0.18},
  risk_inputs: {status: 'OPEN', entry_charges: 20.5, partial_exit_charges: 0, current_stop: 138.2, stop_source: 'MIA_RULE'},
  sizing: {budget: null, budget_label: null, risk_at_stop: 488, one_lot_risk: 244, lots_that_fit: null, reason: 'no personal 1R (T-882): facts only'},
  events: [{type: 'POSITION_OPENED', at: at('09:51:00'), price: 150.4}],
};
const OPEN_NO_LEVELS = {
  ...OPEN_LEVELS, id: 'O2', tradingsymbol: 'BANKNIFTY26OCT56500CE', display_name: 'BANKNIFTY OCT 56500 CE', underlying: 'BANKNIFTY', option_type: 'CE',
  underlying_ltp: null, underlying_as_of: null, underlying_source: null, underlying_reason: 'Signal Engine quote has not been captured',
  lot_size: 30, quantity: 30, max_quantity: 30, avg_price: 210, ltp: 204.5, pnl: -165, unrealised: -165,
  gross_since_entry: -165, gross_since_entry_basis: 'Kite mark × quantity', gross_since_entry_reason: null, opened_at: at('10:20:00'),
  levels: {status: 'UNAVAILABLE', stop: null, targets: [], reasons: ['Orchestrator levels unreachable (simulated)']},
  risk_now: {stop: 196, stop_source: 'USER', risk_at_stop: 512, risk_at_stop_r: 0.09, r_multiple_now: -0.39},
  user_plan: {stop: 196, initial_stop: 196, initial_set_at: at('10:21:00'), set_at: at('10:21:00'), source: 'USER', moves: []},
  events: [],
};
const closed = (i: number, day: string) => ({
  id: `C${i}`, status: 'CLOSED', tradingsymbol: `FEDERALBNK26OCT${200 + i}CE`, display_name: `FEDERALBNK OCT ${200 + i} CE`, underlying: 'FEDERALBNK', option_type: 'CE', kind: 'OPTION',
  exchange: 'NFO', product: 'MIS', side: 'BUY', entry_at: at('10:02:00', day), exit_at: at('10:40:00', day), entry_price: 4.5 + i / 10, exit_price: 5.1 + i / 10,
  quantity: 5000, lots: 1, lot_size: 5000, gross_pnl: 3000, net_pnl: 2930.5,
  gross_since_entry: 3000, gross_since_entry_basis: 'FIFO fills, before charges', gross_since_entry_reason: null,
  charges_since_entry: 69.5, charges_since_entry_basis: 'costs.yaml', charges_since_entry_reason: null,
  net_since_entry: 2930.5, net_since_entry_basis: 'gross_since_entry − charges_since_entry', net_since_entry_reason: null,
  pnl_today: 3000, pnl_today_basis: 'exit-day FIFO fills', pnl_today_reason: null,
  charges_today: 69.5, charges_today_basis: 'today orders', charges_today_reason: null,
  net_today: 2930.5, net_today_basis: 'pnl_today − charges_today', net_today_reason: null,
  r_gross: 1.2, r_net: 1.17, r_multiple: 1.2,
  costs: {brokerage: 40, stt: 18, exchange: 6, sebi: 0.01, stamp_duty: 0.2, gst: 5.29, total: 69.5, orders: 2},
  stop: 4.0, stop_source: 'MIA_RULE', outcome: 'T1_BEFORE_STOP', events: ['TARGET_1_HIT'], hold_minutes: 38,
  levels_at_entry: {stop: 4.0, targets: [5.1 + i / 10, 5.6 + i / 10], method: 'atr', config_version: 'levels-v3'},
});
const POSITIONS = {
  as_of: now.toISOString(), items: [OPEN_LEVELS, OPEN_NO_LEVELS, closed(0, today)],
  day: {realised: 2930.5, closed_gross: 3000, costs: 69.5, unrealised: -22, open_legs: 2, entries_today: 3},
  sync: {last_ok_sync_at: now.toISOString(), last_sync_status: 'OK', market: 'OPEN'},
};
const DEGRADED_EMPTY_POSITIONS = {
  as_of: now.toISOString(), items: [], day: {open_legs: 0},
  sync: {last_sync_status: 'DEGRADED', last_ok_sync_at: null, last_sync_at: now.toISOString(), market: 'OPEN'},
};
const TRADES = {items: [closed(0, today), ...Array.from({length: 9}, (_, i) => closed(i + 1, daysAgo(i + 1)))], totals: null};

async function mockBackends(page: Page, positions = POSITIONS, trades: typeof TRADES | (() => typeof TRADES) = TRADES,
  prices = {items: [], quote: {state: 'LIVE', label: 'live (simulated)'}}, fixtureNow = now) {
  await page.clock.setFixedTime(fixtureNow);
  const json = (body: unknown) => ({contentType: 'application/json', body: JSON.stringify(body)});
  // refuse everything not mocked below (registered first, so the specific routes win)
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    const base = new URL(page.url() === 'about:blank' ? BASE_URL : page.url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === '/api/shell/context')) return route.continue();
    return route.fulfill({status: 503, ...json({detail: 'e2e fixture: not mocked'})});
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json(positions)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json(typeof trades === 'function' ? trades() : trades)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json(prices)));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({enforcement: 'ADVISORY', blocking: false, one_r: null, daily_budget: null, realised_net: 2930.5, open_risk: 1357.2, used: null, used_pct: null, legs: []})));   // T-882 facts-only shape
}

async function largestEmptyAreaRatio(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('[data-testid="pt-v2"]') as HTMLElement;
    const r = root.getBoundingClientRect(), step = 8;
    const cols = Math.ceil(r.width / step), rows = Math.ceil(r.height / step);
    const occupied = Array.from({length: rows}, () => new Uint8Array(cols));
    const mark = (box: DOMRect) => {
      if (box.width < 1 || box.height < 1) return;
      const x0 = Math.max(0, Math.floor((box.left - r.left) / step)), x1 = Math.min(cols - 1, Math.floor((box.right - r.left) / step));
      const y0 = Math.max(0, Math.floor((box.top - r.top) / step)), y1 = Math.min(rows - 1, Math.floor((box.bottom - r.top) / step));
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) occupied[y][x] = 1;
    };
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!node.textContent?.trim()) continue;
      const range = document.createRange(); range.selectNodeContents(node);
      for (const box of range.getClientRects()) mark(box);
    }
    // Count the actual trade surfaces and compact KPI/ladder cards as occupied, just as the Portfolio audit counts its tiles.
    root.querySelectorAll('button, select, input, svg, [role="img"], [data-viz], #pt-band, [data-testid="trade-row"], [data-testid="trade-file"], [data-testid="price-ladder"], [aria-label="Key figures"]').forEach(el => mark(el.getBoundingClientRect()));
    const heights = new Array(cols).fill(0);
    let best = 0;
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) heights[x] = occupied[y][x] ? 0 : heights[x] + 1;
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

test('degraded Tracker sync cannot masquerade as an empty open-trades list', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mockBackends(page, DEGRADED_EMPTY_POSITIONS, {items: [], totals: null});
  await page.goto('/personal-trades?pt=v2');
  await expect(page.getByTestId('positions-sync-warning')).toContainText('An empty list does not confirm that no trades are open', {timeout: 30_000});
  await expect(page.getByText('No open positions. Nothing open right now', {exact: false})).toHaveCount(0);
});

test('T-738 open partial-exit details distinguish the current holding from the original size', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const partial = {...OPEN_LEVELS, quantity: 65, lots: 1, max_quantity: 780, realised: 1484.62,
    risk_inputs: {...OPEN_LEVELS.risk_inputs, partial_exit_charges: 150.13}};
  await mockBackends(page, {...POSITIONS, items: [partial]}, {items: [], totals: null});
  await page.goto('/personal-trades?pt=v2');
  const row = page.getByTestId('trade-row').filter({hasText: '22550 PE'});
  await expect(row).toBeVisible({timeout: 30_000});
  await row.click();
  const file = page.getByTestId('trade-file').filter({hasText: '22550 PE'}).first();
  const summary = file.getByTestId('trade-summary-info');
  await expect(summary).toHaveAttribute('title', /You currently hold 1 lot \(65 qty\).*NIFTY 13th w OCT 22550 PE/);
  await expect(file).toContainText('held 1 of 12 lots');
  await expect(summary).not.toHaveAttribute('title', /You bought/);
});

test('T-932 carried trade events include their IST date while today stays time-only', async ({page}) => {
  const fixtureNow = new Date('2026-10-08T10:00:00+05:30');
  await page.setViewportSize({width: 1366, height: 768});
  const carried = {...OPEN_LEVELS, events: [
    {type: 'POSITION_OPENED', at: '2026-10-07T06:20:00+05:30'},
    {type: 'STOP_HIT', at: '2026-10-08T06:25:00+05:30'},
  ]};
  await mockBackends(page, {...POSITIONS, as_of: fixtureNow.toISOString(), items: [carried]},
    {items: [], totals: null}, undefined, fixtureNow);
  await page.goto('/personal-trades?pt=v2');
  const events = page.getByTestId('trade-events');
  await expect(events).toBeVisible({timeout: 30_000});
  await expect(events).toContainText('7 Oct 06:20');
  await expect(events).toContainText('06:25');
  await expect(events).not.toContainText('8 Oct 06:25');
});

test('T-584 Personal trades flashes the changed open value without changing its day-direction tone', async ({page}) => {
  const sessionNow = now;
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(sessionNow);
  // Keep fixture freshness aligned with the mocked market clock; stale data intentionally has no directional tone.
  const baselinePositions = {...POSITIONS, as_of: sessionNow.toISOString(),
    sync: {...POSITIONS.sync, last_ok_sync_at: sessionNow.toISOString()}};
  await mockBackends(page, baselinePositions);
  let positionRequests = 0;
  const changedPositions = {...baselinePositions, items: baselinePositions.items.map(item => item.id === 'O1'
    ? {...item, pnl: 148, unrealised: 148, gross_since_entry: 148} : item),
  day: {...baselinePositions.day, unrealised: -17}};
  const json = (body: unknown) => ({contentType: 'application/json', body: JSON.stringify(body)});
  let changed = false;
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => {
    positionRequests += 1;
    return route.fulfill(json(changed ? changedPositions : baselinePositions));
  });
  await page.goto('/personal-trades?pt=v2');

  const openValue = page.locator('[data-testid="strip-open"] [class*="tickValue"]');
  const realisedValue = page.locator('[data-testid="strip-realised"] [class*="tickValue"]');
  await expect(page.getByTestId('strip-open')).toContainText('−₹22.00', {timeout: 30_000});
  changed = true;
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('mia-refresh', {detail: {source: 'test'}})));
  await expect.poll(() => positionRequests, {timeout: 5_000}).toBeGreaterThanOrEqual(2);
  await expect(page.getByTestId('strip-open')).toContainText('−₹17.00');
  await expect(openValue).toHaveAttribute('data-flash', 'up');
  await expect(openValue).toHaveAttribute('data-tone', 'down');
  await expect(realisedValue).not.toHaveAttribute('data-flash');
  await expect(openValue).not.toHaveAttribute('data-flash', 'up', {timeout: 1_000});
});

test('T-584 Personal trades reserves its Today strip while the first positions response waits', async ({page}) => {
  const sessionNow = now;
  await page.setViewportSize({width: 1366, height: 768});
  await mockBackends(page);
  let releasePositions!: () => void;
  const pending = new Promise<void>(resolve => { releasePositions = resolve; });
  const json = (body: unknown) => ({contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', async route => {
    await pending;
    await route.fulfill(json(POSITIONS));
  });
  await page.goto('/personal-trades?pt=v2');

  const skeleton = page.getByTestId('personal-kpi-skeleton');
  await expect(skeleton).toBeVisible({timeout: 30_000});
  const placeholder = await skeleton.boundingBox();
  expect(placeholder && placeholder.width > 0 && placeholder.height > 0).toBe(true);
  releasePositions();
  const loaded = page.getByLabel('Today', {exact: true});
  await expect(loaded).toBeVisible({timeout: 30_000});
  await expect(skeleton).toHaveCount(0);
  const finalBox = await loaded.boundingBox();
  expect(finalBox && finalBox.width > 0 && finalBox.height > 0,
    `loading strip ${JSON.stringify(placeholder)}; final strip ${JSON.stringify(finalBox)}`).toBe(true);
  expect(placeholder && finalBox && Math.abs(placeholder.width - finalBox.width) <= 1 && Math.abs(placeholder.height - finalBox.height) <= 1,
    `loading strip ${JSON.stringify(placeholder)} must reserve the final Today strip ${JSON.stringify(finalBox)}`).toBe(true);
  await expect(loaded.locator('[class*="kpiRow"] > [class*="k"]')).toHaveCount(7);
});

// Owner 17 Oct: the session schedule decides closed (F&O closes 15:40 since 3 Aug 2026), so the old '15:30' is gone.
test('T-636 Personal trades post-close freshness is muted and says the market is closed', async ({page}) => {
  const closedAt = new Date('2026-10-08T15:45:00+05:30');
  const closedPositions = {...POSITIONS, as_of: new Date('2026-10-08T15:39:56+05:30').toISOString(),
    sync: {...POSITIONS.sync, last_ok_sync_at: new Date('2026-10-08T15:39:56+05:30').toISOString(), market: 'CLOSED'}};
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(closedAt);
  await mockBackends(page, closedPositions, TRADES, undefined, closedAt);
  await page.goto('/personal-trades?pt=v2');
  await expect(page.getByText('market closed · fills synced 15:39', {exact: true})).toBeVisible({timeout: 30_000});
  await expect(page.getByTestId('pt-v2')).not.toContainText('STALE');
});

test('T-637 a closed trade appears without reload after the in-session 30 s poll', async ({page}) => {
  const sessionNow = now;
  let tradeRequests = 0;
  const emptyTrades = {items: [], totals: null};
  const newClosedTrade = {items: [closed(0, today)], totals: null};
  await page.setViewportSize({width: 1366, height: 768});
  await mockBackends(page, POSITIONS, () => (++tradeRequests === 1 ? emptyTrades : newClosedTrade));
  // This scenario measures elapsed polling/cache time: start at the same fixture instant,
  // then let fastForward advance Date as well as timers. Other scenarios keep Date fixed.
  await page.clock.install({time: sessionNow});
  await page.goto('/personal-trades?pt=v2');
  const closedToggle = page.getByTestId('closed-toggle');
  await expect(closedToggle).toContainText('Closed (0)', {timeout: 30_000});
  await expect.poll(() => tradeRequests).toBe(1);
  if (await closedToggle.getAttribute('aria-expanded') === 'false') await closedToggle.click();
  await page.clock.fastForward(30_000);
  await expect.poll(() => tradeRequests).toBeGreaterThanOrEqual(2);
  await expect(closedToggle).toContainText('Closed (1)');
  await expect(page.locator('[data-testid="closed-group"]')).toContainText('FEDERALBNK OCT 200 CE');
});

for (const width of [1366, 1673]) {
  test(`T-638 personal trade key figures stay in a 3x2 grid at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height: 908});
    await mockBackends(page);
    await page.goto('/personal-trades?pt=v2');
    await expect(page.getByLabel('Key figures')).toBeVisible({timeout: 30_000});
    const grid = await page.getByLabel('Key figures').evaluate(el => ({
      columns: getComputedStyle(el).gridTemplateColumns.split(' ').length,
      cards: el.children.length,
    }));
    expect(grid).toEqual({columns: 3, cards: 6});
  });
}

test('T-638 glossary follows Learn mode and closed trade dates read 9 Sep', async ({page}) => {
  const date = '2026-09-09';
  const fixture = {...closed(0, date), entry_at: at('10:02:00', date), exit_at: at('10:40:00', date)};
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(now);
  await mockBackends(page, POSITIONS, {items: [fixture], totals: null});
  await page.goto('/personal-trades?pt=v2');
  await expect(page.getByRole('dialog', {name: 'Glossary'})).toHaveCount(0);
  const learn = page.getByRole('button', {name: /Learn mode/});
  await learn.click();
  await page.getByRole('button', {name: 'Glossary'}).click();
  await expect(page.getByRole('dialog', {name: 'Glossary'})).toBeVisible();
  await learn.click();
  await expect(page.getByRole('dialog', {name: 'Glossary'})).toHaveCount(0);
  const closedToggle = page.getByTestId('closed-toggle');
  await closedToggle.click();
  await page.getByTestId('trade-row').filter({hasText: 'FEDERALBNK OCT 200 CE'}).click();
  const file = page.getByTestId('trade-file');
  await expect(file).toContainText('9 Sep');
  await expect(file).not.toContainText('09-09');
});

// T-621: long but valid money/R strings must remain readable across the widths in the UI quality baseline.
for (const [width, height] of [[1280, 720], [1366, 768], [1536, 730], [1673, 908]] as const) {
  test(`T-621 personal trades summary figures do not collide at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    const longDay = {...POSITIONS, day: {...POSITIONS.day, costs: 123456789.12}};
    await mockBackends(page, longDay);
    await page.goto('/personal-trades?pt=v2');
    await expect(page.getByTestId('strip-realised')).toBeVisible({timeout: 30_000});
    const facts = await page.evaluate(() => {
      const row = document.querySelector('[data-testid="pt-v2"] #pt-band') as HTMLElement;
      const cells = [...row.children] as HTMLElement[];
      const valueOverflows = cells.flatMap(cell => [...cell.querySelectorAll<HTMLElement>('b')]
        .filter(value => value.scrollWidth > value.clientWidth + 1)
        .map(value => value.textContent));
      const boxes = cells.map(el => { const r = el.getBoundingClientRect(); return {left: r.left, right: r.right, top: r.top, bottom: r.bottom}; });
      const overlaps = boxes.slice(1).some((box, i) => box.left < boxes[i].right - 1 && box.top < boxes[i].bottom - 1 && boxes[i].top < box.bottom - 1);
      return {rowOverflow: row.scrollWidth > row.clientWidth + 1, valueOverflows, overlaps};
    });
    expect(facts.rowOverflow, 'the KPI band fits within its available width').toBe(false);
    expect(facts.valueOverflows, 'every rupee/R figure remains fully readable').toEqual([]);
    expect(facts.overlaps, 'adjacent summary KPIs do not overlap').toBe(false);
  });
}

for (const [width, height] of [[1366, 768], [1673, 908], [1920, 1080]] as const) {
  test(`personal trades v2 at ${width}x${height}: one screen, list, key cards and ladder visible`, async ({page}, info) => {
    await page.setViewportSize({width, height});
    await mockBackends(page);
    await page.goto('/personal-trades?pt=v2');
    const rangeChip = page.getByTestId('range');
    const rangeDates = await rangeChip.locator('input[type="date"]').evaluateAll(inputs => inputs.map(input => (input as HTMLInputElement).value));
    const readableDate = (value: string) => new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Kolkata', weekday: 'short', day: 'numeric', month: 'short',
    }).format(new Date(`${value}T12:00:00+05:30`)).replace(',', '').replace('Sept', 'Sep');
    await expect(rangeChip.locator('summary')).toHaveText(`Range ${readableDate(rangeDates[0])} – ${readableDate(rangeDates[1])}`);
    const file = page.getByTestId('trade-file');
    await expect(file).toBeVisible({timeout: 30_000});
    const rows = page.getByTestId('trade-row');
    await expect(rows.nth(0)).toContainText('BANKNIFTY OCT 56500 CE');
    await expect(rows.nth(1)).toContainText('NIFTY 13th w OCT 22550 PE');
    // This layout fixture is about the NIFTY ladder; select it explicitly now that the newest open leg is default.
    await rows.nth(1).click();
    await expect(file.getByTestId('underlying-spot')).toHaveText(/NIFTY spot ₹22,550\.25 · \d+ (?:s|min) ago/);
    const selected = page.locator('[data-testid="trade-row"][aria-current="true"]');
    await expect(selected.getByTestId('row-underlying-spot')).toHaveText('Spot ₹22,550.25 · 1 min');
    await expect(rows.nth(0).getByTestId('row-underlying-spot')).toHaveText('Spot UNAVAILABLE · quote missing');
    await expect(rows.nth(0).getByTestId('row-underlying-spot')).toHaveAttribute('title', /Signal Engine quote has not been captured/);
    // The explicitly selected NIFTY trade shows the key cards and the ladder.
    await expect(page.locator('[data-testid="trade-row"][aria-current="true"]')).toContainText('22550 PE');
    await expect(rows.first()).toBeInViewport({ratio: 1});
    await expect(rows.nth(1)).toBeInViewport({ratio: 1});
    // V3: open rows carry the levels column
    await expect(rows.first().getByTestId('row-levels')).toContainText('Stop');
    await expect(rows.first().getByTestId('row-levels')).toContainText('T1');
    // V1: the key cards are fully on the first screen (not clipped by the file's own scroller either)
    await expect(page.getByLabel('Key figures')).toBeInViewport({ratio: 1});
    const ladder = page.getByTestId('price-ladder');
    await expect(ladder).toBeInViewport();
    await expect(ladder).toContainText('Target 3');
    await expect(ladder).toContainText('Invalidation');
    if (width >= 1280) {
      // V2: the ladder sits to the RIGHT of the key cards (not below)
      const c = await page.getByLabel('Key figures').boundingBox(), l = await ladder.boundingBox();
      expect(c && l && l.x >= c.x + c.width - 1, 'ladder starts right of the key cards').toBeTruthy();
      expect(c && l && l.y < c.y + c.height, 'ladder overlaps the key cards vertically').toBeTruthy();
      expect(l && l.y + 120 <= height, 'ladder top rows visible at first paint').toBeTruthy();
    }
    if (width >= 1400) {
      const desktopFlow = await page.locator('[data-testid="trade-file-body"]').evaluate(body => {
        const summary = body.children[0] as HTMLElement;
        const flow = body.querySelector(':scope > [data-testid="trade-flow"]') as HTMLElement;   // T-855: the N/A chip row sits before it
        const summaryInfo = summary.querySelector('[data-testid="trade-summary-info"]') as HTMLElement;
        return {
          summaryWidth: summary.clientWidth,
          availableWidth: body.clientWidth - 32,
          summaryInfoWidth: summaryInfo.getBoundingClientRect().width,
          stepColumns: getComputedStyle(flow).gridTemplateColumns.split(' ').length,
        };
      });
      expect(desktopFlow.summaryWidth, 'the trade summary fills the full file width').toBeGreaterThanOrEqual(desktopFlow.availableWidth - 2);
      expect(desktopFlow.summaryInfoWidth, 'the summary sentence stays available in a compact tooltip').toBeLessThanOrEqual(160);
      expect(desktopFlow.stepColumns, 'the numbered steps use at least two columns on a wide screen (T-855: three when the file is wide)').toBeGreaterThanOrEqual(2);
    }
    // no horizontal page scroll and no clipped key text in the strip, list rows, key cards or ladder
    const layout = await page.evaluate(() => {
      const root = document.querySelector('[data-testid="pt-v2"]') as HTMLElement;
      const clipped = [...document.querySelectorAll('[data-testid="pt-v2"] header b, [data-testid="row-levels"] *, [aria-label="Key figures"] dd, [data-testid="price-ladder"] li > span')]
        .filter(el => (el as HTMLElement).scrollWidth > (el as HTMLElement).clientWidth + 1 && getComputedStyle(el).overflow !== 'visible')
        .map(el => (el.textContent || '').slice(0, 40));
      // elements that actually scroll vertically; none may sit inside another (the audit found .root around .list)
      const scrollers = [root, ...root.querySelectorAll('*')].filter(el => /(auto|scroll)/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 1);
      const nested = scrollers.filter(el => scrollers.some(o => o !== el && o.contains(el))).map(el => String((el as HTMLElement).className).slice(0, 40));
      return {
        hScroll: document.documentElement.scrollWidth > innerWidth + 1,
        rootH: root.scrollWidth > root.clientWidth + 1,
        documentOverflow: document.documentElement.scrollHeight > innerHeight + 1,
        rootOverflow: root.scrollHeight > root.clientHeight + 1,
        clipped,
        nested,
      };
    });
    expect(layout.hScroll, 'no horizontal page scroll').toBe(false);
    expect(layout.rootH, 'no horizontal scroll inside the page').toBe(false);
    expect(layout.documentOverflow, 'the page fits in the shell viewport').toBe(false);
    expect(layout.rootOverflow, 'the page root does not grow past its assigned viewport').toBe(false);
    expect(layout.clipped, 'no clipped figures').toEqual([]);
    expect(layout.nested, 'no scroller inside another scroller').toEqual([]);
    if (width === 1366 || width === 1673) {
      const emptyArea = await largestEmptyAreaRatio(page);
      expect(emptyArea, `no empty rectangle exceeds 10% of the viewport at ${width}x${height}`).toBeLessThanOrEqual(0.10);
    }
    const shot = await page.screenshot();
    await info.attach(`pt-v2-fixture-${width}`, {body: shot, contentType: 'image/png'});
    if (process.env.PT_V2_SHOTS) {
      const fs = await import('node:fs');
      fs.mkdirSync(process.env.PT_V2_SHOTS, {recursive: true});
      fs.writeFileSync(`${process.env.PT_V2_SHOTS}/personal-trades-v2-fixture-${width}.png`, shot);
    }
  });
}

for (const [width, height] of [[1366, 768], [1920, 1080]] as const) {
  test(`T-529 trade-row price freshness wraps without clipping at ${width}x${height} @visual`, async ({page}) => {
    // T-807: the prices response overrides the position stamp. Freeze both at the same instant,
    // so CPU contention cannot advance the screenshot's freshness label.
    const priceAt = now;
    await page.clock.setFixedTime(priceAt);
    const livePosition = {...OPEN_LEVELS, price_source: 'KITE_WS_TICK', price_at: '2099-01-01T00:00:00.000Z'};
    const positions = {...POSITIONS, items: [livePosition, OPEN_NO_LEVELS]};
    const prices = {items: [{id: 'O1', ltp: 152.6, source: 'KITE_WS_TICK', price_at: priceAt.toISOString()}],
      quote: {state: 'LIVE', label: 'live (simulated)', stream: {connected: true}}};
    await page.setViewportSize({width, height});
    await mockBackends(page, positions, TRADES, prices);
    await page.goto('/personal-trades?pt=v2');
    const row = page.locator('[data-testid="trade-row"]').filter({hasText: 'NIFTY 13th w OCT 22550 PE'});
    await row.click();
    const freshness = row.locator('[class*="rSub"]');
    await expect(freshness).toContainText('last exchange update');
    await expect(freshness).toContainText('stream live');
    const geometry = await freshness.evaluate(el => ({
      clientWidth: el.clientWidth, scrollWidth: el.scrollWidth,
      whiteSpace: getComputedStyle(el).whiteSpace,
    }));
    expect(geometry.scrollWidth, 'the complete price/freshness line stays visible').toBeLessThanOrEqual(geometry.clientWidth + 1);
    expect(geometry.whiteSpace, 'metadata wraps instead of ellipsizing').not.toBe('nowrap');
    await expect(freshness).toHaveScreenshot(`t529-open-row-${width}.png`);
  });
}

test('T-532 at 1280: selected trade details and ladder fit side by side', async ({page}) => {
  await page.setViewportSize({width: 1280, height: 720});
  await mockBackends(page);
  await page.goto('/personal-trades?pt=v2');
  const row = page.getByTestId('trade-row').filter({hasText: 'NIFTY 13th w OCT 22550 PE'});
  await expect(row).toBeVisible({timeout: 30_000});
  await row.click();
  const levels = row.getByTestId('row-levels');
  for (const label of ['Avg', 'Stop', 'T1', 'R']) await expect(levels).toContainText(label);
  const cards = await page.getByLabel('Key figures').boundingBox();
  const ladder = await page.getByTestId('price-ladder').boundingBox();
  expect(cards && ladder && ladder.x >= cards.x + cards.width - 1, 'the ladder starts beside the key figures at 1280 px').toBeTruthy();
  expect(cards && ladder && ladder.y < cards.y + cards.height, 'the ladder shares the key figures row').toBeTruthy();
  expect(ladder && ladder.x + ladder.width <= 1280, 'the ladder remains inside the viewport').toBeTruthy();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'there is no horizontal page scroll').toBe(true);
  const spot = row.getByTestId('row-underlying-spot');
  await expect(spot).toContainText('Spot ₹22,550.25');
});

// T-541: closed trades fold under one header (collapsed while a trade is open); click, Enter and Space toggle it, a closed
// trade still opens its file, and the choice survives a reload (localStorage).
test('personal trades v2: the closed group toggles and remembers its state', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await mockBackends(page);
  await page.goto('/personal-trades?pt=v2');
  const toggle = page.getByTestId('closed-toggle');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false', {timeout: 30_000});
  await expect(toggle).toContainText('History · Closed (10)');
  await expect(toggle).toContainText('net +₹29,305.00');
  await expect(page.getByTestId('trade-row')).toHaveCount(2);
  await toggle.click();
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByTestId('trade-row')).toHaveCount(12);
  await page.getByTestId('trade-row').filter({hasText: 'FEDERALBNK OCT 203 CE'}).click();
  await expect(page.getByTestId('trade-file')).toContainText('FEDERALBNK OCT 203 CE');
  await toggle.focus();
  await page.keyboard.press('Enter');
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  await page.keyboard.press('Space');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await page.reload();
  await expect(page.getByTestId('closed-toggle')).toHaveAttribute('aria-expanded', 'true', {timeout: 30_000});
});

// T-807: fixture timestamps remain tied to the frozen session clock; labels round to the shared age format.
test('fixture age labels stay tied to the fixture clock after a three-minute delay', async ({page}) => {
  await page.clock.install({time: new Date(now.getTime() + 180_000)});
  await mockBackends(page);
  await page.goto('/personal-trades?pt=v2');
  await page.getByTestId('trade-row').filter({hasText: 'NIFTY 13th w OCT 22550 PE'}).click();
  const spot = page.locator('[data-testid="trade-row"][aria-current="true"]').getByTestId('row-underlying-spot');
  await expect(spot).toHaveText('Spot ₹22,550.25 · 1 min');
  await page.clock.fastForward(180_000);
  await expect(spot).toHaveText('Spot ₹22,550.25 · 1 min');
});
