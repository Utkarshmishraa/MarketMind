import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {BASE_URL} from './support/env';

// T-607 (user 9 Oct ~18:45, live: "width/height cut at the bottom and a horizontal scroll visible"). Personal trades at
// the live laptop's 125%-scaled viewport (1536x730), 1366x768, 1673x908 and 1280x720: the trade list and the trade file
// each get >= 60% of the viewport height, the document is never wider than the viewport, the page does not scroll, and
// the shared shell header is ONE row from 1280 px (on every page). SIMULATED payloads only: every backend request is
// answered here (a catch-all refuses anything unmocked), so no live market data and no live personal P&L is read or
// captured. The clock is fixed to a trading-day session time. Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t607   (the gate: bash scripts/client-e2e.sh)
// T607_SHOTS=<dir> (and T607_TAG=before|after) also writes the screenshots.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const AT = '2026-10-08T11:41:58+05:30';   // Thursday 8 Oct 2026, mid-session
const NOW = new Date(AT);
const istDay = (d: Date) => new Date(d.getTime() + 330 * 60_000).toISOString().slice(0, 10);
const today = istDay(NOW);
const at = (hms: string, day = today) => new Date(`${day}T${hms}+05:30`).toISOString();
const daysAgo = (n: number) => istDay(new Date(NOW.getTime() - n * 86_400_000));

// A long contract name on purpose (the live overflow suspect), plus a no-levels leg and ten closed trades.
const OPEN_LEVELS = {
  id: 'O1', status: 'OPEN', tradingsymbol: 'SENSEX2610871500PE', display_name: 'SENSEX 8th w OCT 71500 PE (fixture, long contract name)', underlying: 'SENSEX', option_type: 'PE',
  kind: 'OPTION', exchange: 'BFO', product: 'NRML', side: 'BUY', quantity: 40, lots: 2, lot_size: 20, max_quantity: 40, avg_price: 150.4,
  ltp: 152.6, pnl: 88, unrealised: 88, gross_since_entry: 88, gross_since_entry_basis: 'Kite mark × quantity', gross_since_entry_reason: null,
  // Closed-market fix: a fresh stream tick (only that is "stream live"; the stream's last trade now reads "no trade since")
  realised: 0, pnl_pct: 1.46, opened_at: at('09:51:00'), price_source: 'KITE_WS_TICK', price_at: at('11:41:50'),
  levels: {status: 'AVAILABLE', stop: 138.2, targets: [162.5, 171.0, 184.25], underlying_invalidation: 81710, method: 'atr', config_version: 'levels-v3'},
  risk_now: {stop: 138.2, stop_source: 'MIA_RULE', risk_at_stop: 488, risk_at_stop_r: 0.08, r_multiple_now: 0.18},
  risk_inputs: {status: 'OPEN', entry_charges: 20.5, partial_exit_charges: 0, current_stop: 138.2, stop_source: 'MIA_RULE'},
  sizing: {budget: null, budget_label: null, risk_at_stop: 488, one_lot_risk: 244, lots_that_fit: null, reason: 'no personal 1R (T-882): facts only'},
  events: [{type: 'POSITION_OPENED', at: at('09:51:00'), price: 150.4}],
};
const OPEN_NO_LEVELS = {
  ...OPEN_LEVELS, id: 'O2', tradingsymbol: 'BANKNIFTY26OCT56500CE', display_name: 'BANKNIFTY OCT 56500 CE', underlying: 'BANKNIFTY', option_type: 'CE', exchange: 'NFO',
  lot_size: 30, quantity: 30, max_quantity: 30, lots: 1, avg_price: 210, ltp: 204.5, pnl: -165, unrealised: -165,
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
  as_of: NOW.toISOString(), items: [OPEN_LEVELS, OPEN_NO_LEVELS, closed(0, today)],
  day: {realised: 2930.5, closed_gross: 3000, costs: 69.5, unrealised: -77, open_legs: 2, entries_today: 3},
  sync: {last_ok_sync_at: NOW.toISOString(), last_sync_status: 'OK', market: 'OPEN'}, quote: {stream: {connected: true}},
};
const TRADES = {items: [closed(0, today), ...Array.from({length: 9}, (_, i) => closed(i + 1, daysAgo(i + 1)))], totals: null};

type Status = 'calm' | 'warnings';
async function mockBackends(page: Page, status: Status = 'calm') {
  const json = (body: unknown, code = 200) => ({status: code, contentType: 'application/json', body: JSON.stringify(body)});
  const base = new URL(BASE_URL);
  await page.route('**/*', async route => {   // refuse everything not mocked below (registered first, so specific routes win)
    const u = new URL(route.request().url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(u)) return route.fallback();
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  const warn = status === 'warnings';
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json(POSITIONS)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json(TRADES)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'LIVE', label: 'live (simulated)'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({enforcement: 'ADVISORY', blocking: false, one_r: null, daily_budget: null, realised_net: 2930.5, open_risk: 1000, used: null, used_pct: null, legs: [],
    account: {live_cash: 152340.5, live_cash_as_of: new Date(NOW.getTime() - 60_000).toISOString(), opening_balance: 150000, unavailable: null}})));   // T-837
  // shell status: a calm session, or every warning at once (unverified calendar, Kite expired, a remote data source)
  await page.route('**/mia-backend/orchestrator/api/orchestrator/session/mode*', route => route.fulfill(warn
    ? json({detail: 'down'}, 503)
    : json({mode: 'LIVE', session: 'ACTIVE', trading_day: true, calendar_verified: true, label: 'LIVE', closes_in_seconds: 13_000})));
  await page.route('**/broker/kite/status*', route => route.fulfill(json(warn ? {connected: false, hasCredentials: true, tokenExpired: true} : {connected: true, hasCredentials: true})));
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json({indices: [{symbol: 'NIFTY', timestamp: new Date(NOW.getTime() - 3000).toISOString()}]})));
  await page.route('**/data-sources*', route => route.fulfill(json({selection: warn ? {indices: 'REPLAY'} : {market_data: 'KITE'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/settings-overview*', route => route.fulfill(json({settings: [
    {id: 'rules.trading_mode', value: 'SHADOW', display: 'SHADOW'}]})));
}

async function open(page: Page, width: number, height: number, path = '/personal-trades', status: Status = 'calm', selectLong = false) {
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(NOW);
  await mockBackends(page, status);
  await page.goto(path);
  if (selectLong && path === '/personal-trades') {
    const longOpen = page.getByTestId('trade-row').filter({hasText: '71500 PE'});
    await expect(longOpen).toBeVisible({timeout: 30_000});
    // select the row on its last line: since T-1479 the long name wraps to two lines and a click on the name itself
    // opens its quick view (T-1475), which this test does not want
    const rowBox = await longOpen.boundingBox();
    await longOpen.click({position: {x: 12, y: (rowBox?.height ?? 40) - 8}});
  }
  await page.addStyleTag({content: 'nextjs-portal { display: none !important; }'});   // dev-only error overlay
}

/** Heights of the shell header, the list and trade-file scrollers, and every overflow fact, measured in the page. */
async function facts(page: Page) {
  return page.evaluate(() => {
    const h = (sel: string) => { const el = document.querySelector(sel); return el ? el.getBoundingClientRect().height : 0; };
    const doc = document.documentElement;
    // the widest element sticking out past the viewport, for the failure message
    let widest = '';
    let right = innerWidth;
    for (const el of document.querySelectorAll('body *')) {
      const r = el.getBoundingClientRect();
      if (r.width && r.right > right + 1 && getComputedStyle(el).position !== 'fixed') { right = r.right; widest = `${el.tagName}.${String((el as HTMLElement).className).slice(0, 50)} → ${Math.round(r.right)}`; }
    }
    const content = document.getElementById('shell-content');
    return {
      vh: innerHeight, vw: innerWidth, scrollWidth: doc.scrollWidth,
      header: h('[data-testid="shell-header"]'),
      // T-1394 port: the trade list is the template's list column, the trade file is its main column (head + cards)
      list: h('[data-testid="pt-page"] .ui-list'), body: h('[data-testid="pt-page"] .ui-main'),
      docScroll: doc.scrollHeight > innerHeight + 1,
      contentScroll: content ? content.scrollHeight > content.clientHeight + 1 : false,
      widest,
    };
  });
}

async function largestEmptyAreaRatio(page: Page) {
  return page.evaluate(() => {
    const root = document.querySelector('[data-testid="pt-page"]') as HTMLElement;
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
    root.querySelectorAll('button, select, input, svg, canvas, [role="img"], [data-viz], .ui-kpi, [data-testid="trade-row"], [data-testid="trade-head"], [data-testid="price-ladder"], [aria-label="Key figures"]')
      .forEach(el => mark(el.getBoundingClientRect()));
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

const SIZES = [[1536, 730], [1366, 768], [1673, 908], [1280, 720]] as const;

for (const [width, height] of SIZES) {
  test(`T-607 personal trades at ${width}x${height}: list and trade file >= 60% high, no page scroll, one-row header`, async ({page}, info) => {
    await open(page, width, height);
    // T-1394 port: the trade file is the selected trade's cards; the closed group is Closed today (1) + History (9 earlier);
    // realised today is the KPI "Net today" (whole rupees; the exact contract figures are in its drawer)
    await expect(page.locator('[data-card="now"]')).toBeVisible({timeout: 60_000});
    await expect(page.locator('[data-testid="trade-row"][aria-current="true"]')).toContainText('BANKNIFTY OCT 56500 CE');
    await expect(page.locator('[data-chip="mode"]')).toHaveAttribute('title', 'mode UNAVAILABLE');
    await expect(page.getByTestId('lane-closed-today').getByTestId('trade-row')).toHaveCount(1);
    await expect(page.getByTestId('history-link')).toContainText('History (9)');
    await expect(page.locator('[data-kpi="net"] .ui-kpi-value')).toHaveText('₹2,931');
    await expect(page.locator('[data-card="now"]')).toContainText('−₹165.00');
    await page.mouse.move(0, 0);
    await page.waitForTimeout(400);
    const shot = await page.screenshot();
    await info.attach(`t607-${width}x${height}`, {body: shot, contentType: 'image/png'});
    if (process.env.T607_SHOTS) {
      const fs = await import('node:fs');
      fs.mkdirSync(process.env.T607_SHOTS, {recursive: true});
      fs.writeFileSync(`${process.env.T607_SHOTS}/${process.env.T607_TAG || 'after'}-personal-trades-${width}x${height}.png`, shot);
    }
    const f = await facts(page);
    expect(f.scrollWidth, `document never wider than the viewport (${f.widest})`).toBe(f.vw);
    expect(f.docScroll, 'no page-level vertical scroll').toBe(false);
    expect(f.contentScroll, 'the shell content area does not scroll').toBe(false);
    expect(f.header, 'shell header is one row from 1280 px').toBeLessThanOrEqual(64);
    expect(f.list / f.vh, `trade list ${Math.round(f.list)} px of ${f.vh}`).toBeGreaterThanOrEqual(0.6);
    expect(f.body / f.vh, `trade file ${Math.round(f.body)} px of ${f.vh}`).toBeGreaterThanOrEqual(0.6);
    // T-1394 port: 15 %, as in personal-trades-v2-layout: the 4-row grid grows a short card down into free cells and the
    // fixed-width list column ends under its few rows (spec 3.3 / 3.4); more is a defect
    expect(await largestEmptyAreaRatio(page), `largest empty region stays below 15% of the viewport at ${width}x${height}`).toBeLessThanOrEqual(0.15);
    // honest status stays visible in the one-row header: phase, Kite, unavailable mode, the clock
    for (const chip of ['phase', 'kite', 'mode', 'clock']) await expect(page.locator(`[data-chip="${chip}"]`)).toBeInViewport({ratio: 1});
    // nothing in the header or the toolbar is clipped at the right edge
    await expect(page.locator('[data-control="refresh"]')).toBeInViewport({ratio: 1});
    await expect(page.locator('[data-control="menu"]')).toBeInViewport({ratio: 1});   // T-1399: density is in the ? menu
    await expect(page.getByRole('link', {name: 'Current page'})).toHaveCount(0);
    // T-1394 port: the date range chip lives on Trades › History; on Today the way there (History link) is on screen
    await expect(page.getByTestId('history-link')).toBeInViewport({ratio: 1});
    // T-550: the price freshness label is shown: the selected trade's list row says how fresh its price is
    await expect(page.locator('[data-testid="trade-row"][aria-current="true"]')).toContainText('stream live');
  });
}

// T-587 port (T-1394 spec 6.3): the long trade summary is the first line of the "Now" card; the card keeps its grid slot
// (its body scrolls inside, the page never grows), the long name is cut in the head with the full name in its title, the
// key figures are in the Now card's drawer and the ladder is on the Targets card. Replaced: the "Trade summary" info
// tooltip button (the sentence is visible text now, inside its fixed-size card).
for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-587 long trade summary stays inside its card at ${width}x${height}`, async ({page}) => {
    await open(page, width, height, '/personal-trades', 'calm', true);
    const now = page.locator('[data-card="now"]');
    await expect(now).toBeVisible({timeout: 60_000});
    await expect(page.locator('[data-testid="trade-row"][aria-current="true"]')).toContainText('71500 PE');
    await expect(now.getByTestId('trade-sentence')).toHaveText(/You currently hold 2 lots/);
    await expect(now).toBeInViewport({ratio: 1});
    await expect(page.getByTestId('trade-head').getByRole('heading')).toHaveAttribute('title', 'SENSEX 8th w OCT 71500 PE (fixture, long contract name)');
    expect(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight + 1), 'the page does not grow').toBe(true);
    await expect(page.locator('[data-card="targets"]').getByTestId('price-ladder')).toBeVisible();
    await now.locator('.ui-card-title').click();
    await expect(page.locator('.ui-drawer[data-open="true"] [aria-label="Key figures"]')).toBeVisible();
  });
}

test('T-607 no horizontal scroll at any width from 1280 to 1920', async ({page}) => {
  await open(page, 1280, 720);
  await expect(page.locator('[data-card="now"]')).toBeVisible({timeout: 60_000});   // T-1394: the trade file is the cards
  await expect(page.locator('[data-chip="mode"]')).toHaveAttribute('title', 'mode UNAVAILABLE');
  for (let width = 1280; width <= 1920; width += 32) {
    await page.setViewportSize({width, height: 760});
    await page.waitForTimeout(60);
    const f = await facts(page);
    expect(f.scrollWidth, `width ${width}: ${f.widest}`).toBe(f.vw);
    expect(f.header, `width ${width}: header one row`).toBeLessThanOrEqual(64);
  }
});

test('T-607 every warning stays visible in the one-row header at 1280', async ({page}) => {
  await open(page, 1280, 720, '/personal-trades', 'warnings');
  // T-1399: the Market panel shows the plain word ("Kite logged out", red); the expiry words are its title
  await expect(page.locator('[data-chip="kite"]')).toHaveText('Kite logged out', {timeout: 60_000});
  await expect(page.locator('[data-chip="kite"]')).toHaveAttribute('title', /expired/i);
  await expect(page.locator('[data-chip="phase"]')).toContainText('UNVERIFIED');
  await expect(page.locator('[data-chip="data"]')).toContainText('REPLAY');
  for (const width of [1280, 1360, 1440, 1536, 1600]) {
    await page.setViewportSize({width, height: 720});
    await page.waitForTimeout(80);
    for (const chip of ['phase', 'kite', 'data', 'mode', 'clock']) await expect(page.locator(`[data-chip="${chip}"]`), `${chip} at ${width}`).toBeInViewport({ratio: 1});
    await expect(page.locator('[data-control="menu"]'), `? menu at ${width}`).toBeInViewport({ratio: 1});
    expect((await facts(page)).header, `header one row at ${width}`).toBeLessThanOrEqual(64);
  }
  await page.setViewportSize({width: 1280, height: 720});
  const f = await facts(page);
  expect(f.header).toBeLessThanOrEqual(64);
  expect(f.scrollWidth).toBe(f.vw);
  // the full text is in the tooltip; T-1399: the Kite word is in the Market panel, the login place is named there
  await expect(page.locator('[data-chip="kite"]')).toHaveAttribute('title', /log in on the live PC/);
  await expect(page.getByTestId('kite-warn').getByRole('link', {name: 'System › Kite'})).toHaveCount(1);
});

for (const path of ['/dashboard', '/portfolio', '/ai/news']) {
  test(`T-607 the shell header is one row at 1280 on ${path}`, async ({page}) => {
    await open(page, 1280, 720, path);
    await expect(page.locator('[data-chip="mode"]')).toHaveAttribute('title', 'mode UNAVAILABLE');
    const f = await facts(page);
    expect(f.header).toBeLessThanOrEqual(64);
    expect(f.scrollWidth, f.widest).toBe(f.vw);
  });
}

// T-607 port (T-1394 spec 3.2): the 7-tile summary band and its collapse toggle were retired; the KPI strip that replaced
// it is always one row of the template's KPI height, so there is nothing to collapse. Kept: the day's figures take one
// line, and every hidden KPI stays one click away (the 6th is in the 5th KPI's drawer at 1366).
test('T-607 the day figures are one KPI row (the collapsible band is retired)', async ({page}) => {
  await open(page, 1366, 768);
  const strip = page.locator('.ui-kpis');
  await expect(strip.locator('[data-kpi="net"] .ui-kpi-value')).not.toHaveText('…', {timeout: 60_000});
  await expect(page.getByTestId('band-toggle')).toHaveCount(0);
  const box = await strip.boundingBox();
  const kpi = await strip.locator('[data-kpi="net"]').boundingBox();
  expect(box && kpi && Math.abs(box.height - kpi.height) <= 1, `one row (strip ${box?.height} px, KPI ${kpi?.height} px)`).toBe(true);
  await expect(strip).toHaveAttribute('data-kpi-visible', '5');
  await strip.locator('[data-kpi="giveback"]').click();
  await expect(page.locator('.ui-drawer[data-open="true"] [data-kpi-extra="streak"]')).toBeAttached();
});

test('T-1012 no closed trades has one reason across the today totals', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await mockBackends(page);
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items: []})}));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items: []})}));
  await page.goto('/personal-trades');
  // T-1394 port: the band's realised / gross / charges tiles are the KPI "Net today" and its drawer. Kept: no closed trade
  // is one reason ("No trades"), never "not available" three times; gross and charges have no figure of their own.
  const net = page.locator('[data-kpi="net"]');
  await expect(net.locator('.ui-kpi-value')).toHaveText('No trades', {timeout: 30_000});
  await expect(net).not.toContainText('Not available');
  await expect(page.getByTestId('lane-closed-today')).toContainText('No trades closed today.');
  await expect(page.getByTestId('pt-page').getByText('No trades closed today')).toHaveCount(1);
  await net.click();
  const detail = page.locator('.ui-drawer[data-open="true"]').getByTestId('net-today-detail');
  await expect(detail).toContainText('Charges today: not available');
});


// T-618 visual regression: Personal trades on this fixture (fixed clock, every backend mocked, calm shell status).
for (const [width, height] of VISUAL_SIZES) {
  test(`visual: personal trades v2 at ${width}x${height}`, VISUAL, async ({page}) => {
    linuxOnly();
    await open(page, width, height);
    await expect(page.locator('[data-testid="trade-row"][aria-current="true"]')).toContainText('BANKNIFTY OCT 56500 CE', {timeout: 60_000});
    await expect(page.locator('[data-chip="mode"]')).toHaveAttribute('title', 'mode UNAVAILABLE');
    await expect(page.locator('[data-testid="trade-row"][aria-current="true"]')).toContainText('stream live');   // T-1394: the row's price line
    // The mocked Tracker figures update just after mount; let the 400 ms value-change cue finish before pixel comparison.
    await page.waitForTimeout(450);
    await expectScreen(page, `personal-trades-v2-${width}x${height}`);
  });
}

// T-839 (owner 16 Oct): the Kite chip counted the index-quote age (2-15 s, reset every poll), which read as a connection
// timer restarting on every page. With the login time from /broker/kite/status it shows "since HH:MM", unchanged after a
// page change and a reload. The shell now uses plain wording while keeping this login-time contract.
test('T-839 Kite chip shows the login time and keeps it across pages', async ({page}) => {
  await open(page, 1366, 768);
  const since = new Date(NOW.getTime() - 2 * 3600_000).toISOString();
  const hhmm = new Date(Date.parse(since) + 5.5 * 3600_000).toISOString().slice(11, 16);
  await page.route('**/broker/kite/status*', route => route.fulfill({status: 200, contentType: 'application/json',
    body: JSON.stringify({connected: true, hasCredentials: true, connectedSince: since})}));
  await page.reload();
  // T-1399: one plain word in the Market panel ("Kite OK"); the login time is in its full words (title)
  const chip = page.locator('[data-chip="kite"]');
  await expect(chip).toHaveAttribute('title', new RegExp(`Kite connected · ${hhmm}`), {timeout: 30_000});
  await page.goto('/ai/news');
  await expect(page.locator('[data-chip="kite"]')).toHaveAttribute('title', new RegExp(`Kite connected · ${hhmm}`), {timeout: 30_000});
});

// T-837 (owner 16 Oct): the account cash from risk-day, with its read time. T-1394 port (spec 6.3): it moved to
// Trades › Holdings (KPI "Cash" with its age, and the "Cash and margin" card); the Today page no longer repeats it.
test('T-837 Trades › Holdings shows the Kite cash balance', async ({page}) => {
  await open(page, 1366, 768);
  await expect(page.locator('[data-card="now"]')).toBeVisible({timeout: 60_000});
  expect(await page.evaluate(() => (document.querySelector('[data-testid="pt-page"] .ui-page') as HTMLElement).innerText)).not.toMatch(/Kite cash|1,52,340/);
  await page.goto('/portfolio');
  const cash = page.locator('[data-kpi="cash"]');
  await expect(cash.locator('.ui-kpi-value')).toHaveText('₹1.52 L', {timeout: 30_000});   // the KPI money format (lib/ui-core/money.js)
  // T-1445: the cash read is 1 min old (fresh): no age chip, its exact read time 11:40:58 is the tooltip
  await expect(cash).toHaveAttribute('data-age', 'fresh');
  await expect(cash.locator('.ui-kpi-age')).toHaveText('');
  await expect(cash).toHaveAttribute('title', /updated 11:40:58/);
  await expect(page.locator('[data-card="cash"]')).toContainText('1,52,340.50');
});

// T-855 (owner 16 Oct: the trade file wasted space): steps that do not apply are one chip row; no dashed N/A boxes and no
// side column; the events sit in the same grid as the other boxes.
// T-1394 port: the boxes are the template's cards (full grid width by construction); the N/A chip row is in the "How the
// money is counted" card's drawer; still no dashed N/A boxes and no side column; the events are a card of the same grid.
test('T-855 trade file: N/A steps are chips, the boxes use the full width', async ({page}) => {
  await open(page, 1366, 768);
  await page.locator('[data-card="basis"] .ui-card-title').click({timeout: 30_000});
  // T-1433: the N/A chips sit behind "More" in that drawer
  await page.locator('.ui-drawer[data-open="true"] summary', {hasText: 'More'}).click();
  const chips = page.locator('.ui-drawer[data-open="true"]').getByTestId('na-steps');
  await expect(chips).toBeVisible();
  await expect(chips).toContainText('Approval · your own trade');
  await page.keyboard.press('Escape');
  await expect(page.locator('[data-testid="pt-page"] .ui-main section[data-state="na"]')).toHaveCount(0);
  await expect(page.locator('[data-testid="pt-page"] .ui-main aside')).toHaveCount(0);
  await expect(page.locator('[data-card="events"]').getByTestId('trade-events')).toBeVisible();
});

test('Risk and size explains the loss to the entry stop in plain words', async ({page}) => {
  await open(page, 1366, 768);
  const lead = page.getByTestId('step-lead').filter({hasText: 'Your stop at entry'});
  await expect(lead).toContainText('. A loss down to the stop is 1 trade R: the risk you planned.');
  await expect(lead).not.toContainText('a loss to there');
});
