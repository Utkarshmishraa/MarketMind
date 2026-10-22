import {test, expect, type Page} from './support/test';
import {VISUAL, VISUAL_SIZES, expectScreen, linuxOnly} from './support/visual';
import {BASE_URL} from './support/env';

// T-610 (user 9 Oct ~19:05): on the Live chart (chart v2) the left and right side panels are wider, the chart a little
// smaller, and the text that sat above the chart (timeframe reasons, legend, freeze line, notes) is below it, so the
// chart starts directly under its compact toolbar. No page-level scroll and no sideways scroll at 1280-1920.
// SIMULATED payloads only: every backend request is answered here and anything unmocked fails closed (503), so no live
// market data and no live personal trade is read or captured. The clock is fixed to a trading-day session time.
// Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t610-live-chart-layout   (the gate: bash scripts/client-e2e.sh)
// CHART_SHOTS=<dir> (and CHART_TAG=before|after) also writes the screenshots.
//
// Measured on this fixture (shell header of 9 Oct, comfort density), BEFORE (b16448c) -> AFTER:
//   1536x730: rail 240 -> 337 px, context 280 -> 337 px, chart 898 -> 745 px wide, toolbar->chart gap 52 -> 8 px,
//             chart root scrolled 1618 > 569 px -> no page scroll (chart 337 px tall; 429 px with the T-607 header)
//   1673x908: rail 240 -> 368 px, context 280 -> 368 px, chart 1035 -> 819 px wide, toolbar->chart gap 52 -> 8 px
//   1280x720: rail 240 -> 278, context 280 -> 280, chart 642 -> 604; 1920x1080: 240/280 -> 425/425, chart 1282 -> 952
// The live page before the change (9 Oct 19:17, read-only): rail 240, context 280, and 96 px of text between the
// toolbar controls and the chart (timeframe reasons, legend, freeze line); its chart root scrolled 8369 > 569 px.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const AT = '2026-10-08T11:41:58+05:30';   // Thursday 8 Oct 2026, a CAS-era trading day, mid-session
const D = '2026-10-08';
const sec = (hms: string) => Math.floor(Date.parse(`${D}T${hms}+05:30`) / 1000);
const iso = (hms: string) => new Date(sec(hms) * 1000).toISOString();
const BEFORE = {rail: 240, context: 280};   // px at every width >= 1181 before T-610 (fixed grid columns)

function candles(base: number, step: number) {   // 5-minute candles 09:15 -> 11:40, a gentle zig-zag (SIMULATED)
  const out = [];
  for (let t = sec('09:15:00'), i = 0; t <= sec('11:40:00'); t += 300, i += 1) {
    const c = base + i * step * 0.4 + (i % 3 === 0 ? -step : step) * 0.8;
    out.push({time: t, open: +(c - step * 0.5).toFixed(2), high: +(c + step).toFixed(2), low: +(c - step).toFixed(2), close: +c.toFixed(2), volume: 1000 + i * 37});
  }
  return out;
}
const leg = (id: string, name: string, ts: string, qty: number, status: 'OPEN' | 'CLOSED', opened: string, pnl: number) => ({
  id, tradingsymbol: ts, display_name: `${name} (fixture)`, underlying: 'NIFTY', kind: 'OPTION', option_type: name.endsWith('CE') ? 'CE' : 'PE',
  expiry: '2026-10-13', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: qty, status, avg_price: 118.6, avg_basis: 'FILLS_FIFO_V1',
  anchor_entry: 118.2, opened_at: iso(opened), opened_at_basis: 'FIRST_FILL', pnl, realised: status === 'CLOSED' ? pnl : 0, ltp: 121.4,
  entry_price: 118.6, exit_price: status === 'CLOSED' ? 121 : null, closed_at: status === 'CLOSED' ? iso('11:30:00') : null,
  levels: {status: 'AVAILABLE', stop: 108, current_stop: 112, targets: [131.6, 140], underlying_invalidation: 25110},
});
const POSITIONS = [
  leg('P1', 'NIFTY 13th w OCT 25200 CE', 'NIFTY26O1325200CE', 130, 'OPEN', '11:12:04', 360),
  leg('P2', 'NIFTY 13th w OCT 25100 PE', 'NIFTY26O1325100PE', 65, 'CLOSED', '10:05:00', -210),
  leg('P3', 'NIFTY 13th w OCT 25300 CE', 'NIFTY26O1325300CE', 65, 'CLOSED', '09:41:00', 145),
  leg('P4', 'NIFTY 13th w OCT 25000 PE', 'NIFTY26O1325000PE', 130, 'CLOSED', '09:30:00', -95),
];
const JOURNAL = {status: 'AVAILABLE', as_of: iso('11:41:00'), items: [
  {trade_id: 't1', order_id: 'o1', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 65, price: 118.2, at: iso('11:12:04')},
  {trade_id: 't2', order_id: 'o2', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 65, price: 119.0, at: iso('11:31:40')},
]};
const IDEAS = [{idea_id: 'I1', symbol: 'HDFCBANK', kind: 'EQUITY', status: 'PENDING', opened_session: D}, {idea_id: 'I2', symbol: 'NIFTY', underlying: 'NIFTY', kind: 'OPTION', status: 'ACTIVE', opened_session: D,
  entry_at: iso('11:35:00'), contract: {display_name: 'NIFTY 13th w OCT 25200 CE (fixture)', tradingsymbol: 'NIFTY26O1325200CE', exchange: 'NFO'}, underlying_invalidation: 25110},
{idea_id: 'I3', symbol: 'RELIANCE', kind: 'EQUITY', status: 'APPROACHING', opened_session: D, events: [{type: 'APPROACHING', at: iso('11:30:00')}]},
{idea_id: 'I4', symbol: 'DABUR', kind: 'EQUITY', status: 'WATCH_ONLY', opened_session: D, events: [{type: 'WATCHLIST', at: iso('11:20:00')}]},
{idea_id: 'YESTERDAY', symbol: 'OLDWATCH', kind: 'EQUITY', status: 'WATCH_ONLY', opened_session: '2026-10-07',
  events: [{type: 'WATCHLIST', at: new Date(Date.parse('2026-10-07T11:20:00+05:30')).toISOString()}]}];

async function mockBackends(page: Page, requestedHistory: Array<{symbol: string | null; exchange: string | null; interval?: string | null}> = []) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.addInitScript(() => {
    const browser = window as any;
    browser.__miaSseUrls = [];
    browser.__miaPriceStreamFixture = {packet: {source: 'KITE_WEBSOCKET', ws: {connected: true}, prices: []}};
    class FixtureEventSource extends EventTarget {
      url: string;
      readyState = 1;
      onmessage: ((event: MessageEvent) => void) | null = null;
      onerror: ((event: Event) => void) | null = null;
      onopen: ((event: Event) => void) | null = null;
      constructor(url: string) {
        super();
        this.url = String(url);
        browser.__miaSseUrls.push(this.url);
        queueMicrotask(() => {
          this.onopen?.(new Event('open'));
          const fixture = browser.__miaPriceStreamFixture;
          if (fixture && this.url.includes('/api/zerodha/prices/stream')) {
            this.onmessage?.({data: JSON.stringify(fixture.packet)} as MessageEvent);
          }
        });
      }
      close() { this.readyState = 2; }
    }
    Object.defineProperty(window, 'EventSource', {configurable: true, writable: true, value: FixtureEventSource});
  });
  await page.route('**/*', async route => {   // refuse everything not mocked below (registered first, so specific routes win)
    const u = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && !u.pathname.startsWith('/api/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-610 fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({items: POSITIONS})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/ideas*', route => {
    const session = new URL(route.request().url()).searchParams.get('session');
    const items = session ? IDEAS.filter(idea => idea.opened_session === session) : IDEAS;
    return route.fulfill(json({mode: 'LIVE', items}));
  });
  await page.route('**/api/orchestrator/events', route => route.fulfill({status: 200, contentType: 'text/event-stream', body: ': connected\n\n'}));
  await page.route('**/mia-backend/server/broker/kite/trade-journal*', route => route.fulfill(json(JOURNAL)));
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => {
    const query = new URL(route.request().url()).searchParams;
    const symbol = query.get('symbol') || 'NIFTY';
    requestedHistory.push({symbol: query.get('symbol'), exchange: query.get('exchange'), interval: query.get('interval')});
    const option = /\d(CE|PE)$/.test(symbol);
    return route.fulfill(json({symbol, source: 'fixture', is_index: !option && symbol.includes('NIFTY'),
      candles: option ? candles(112, 1.2) : candles(25080, 9), levels: option ? {} : {pdh: 25201, pdl: 25061}}));
  });
}

test('retired chart=v1 URLs still open v2 and expose the index rail', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart?chart=v1');

  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  const indices = page.locator('[data-rail="indices"]');
  await expect(indices).toBeVisible();
  await expect.poll(() => indices.evaluate(el => (el as HTMLDetailsElement).open)).toBe(true);
  await expect(indices.getByRole('button', {name: 'Bank NIFTY'})).toBeVisible();
  await expect(indices.getByRole('button', {name: 'Midcap NIFTY'})).toBeVisible();
  await expect(page.getByRole('link', {name: 'Back to the current chart'})).toHaveCount(0);
});

test('idea rail groups active, approaching and watch-only rows with clearly labeled IST timestamps', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  const ideas = page.locator('[data-rail="ideas"]');
  await ideas.locator(':scope > summary').click();

  const active = ideas.locator('[data-idea-group="active"]');
  const approaching = ideas.locator('[data-idea-group="approaching"]');
  const watch = ideas.locator('[data-idea-group="watch"]');
  await expect(active).toContainText('Active');
  await expect(active).toContainText('NIFTY');
  await expect(active).toContainText('Triggered 8 Oct 2026, 11:35 IST');
  await expect(ideas.locator('[data-idea-group="other"]')).toContainText('HDFCBANK');
  await approaching.locator('summary').click();
  await expect(approaching).toContainText('RELIANCE');
  await expect(approaching).toContainText('Approaching since 8 Oct 2026, 11:30 IST');
  await watch.locator('summary').click();
  await expect(watch).toContainText('DABUR');
  await expect(watch).toContainText('Watching since 8 Oct 2026, 11:20 IST');
  await expect(watch).not.toContainText('OLDWATCH');
});

test('idea rail reports when the current-session ideas feed cannot refresh', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.route('**/mia-backend/orchestrator/api/orchestrator/ideas*', route =>
    route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'unavailable'})}));
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await expect(page.getByTestId('live-chart-ideas-error')).toHaveText('Idea refresh failed; listed rows may be stale.');
  await expect(page.locator('[data-rail="ideas"] > summary')).toContainText(/Ideas\s*0/i);
});

test('chart subscribes to Kite WebSocket ticks and paints the live forming bar', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.addInitScript(() => {
    (window as any).__miaPriceStreamFixture = {
      packet: {source: 'KITE_WEBSOCKET', ws: {connected: true}, prices: [{symbol: 'NIFTY26O1325200CE', exchange: 'NFO', ltp: 123.45, priceAt: '2026-10-08T06:11:55+00:00'}]},
    };
  });
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  await expect(page.getByTestId('live-chart-last-price')).toContainText('Kite WebSocket');
  await expect(page.getByTestId('live-chart-last-price')).toContainText('123.45');
  await expect(page.getByTestId('live-chart-last-price')).toHaveAttribute('data-age', 'LIVE');
  await expect(page.getByTestId('live-chart-frame')).toHaveAttribute('data-live-candle', String(sec('11:40:00')));
  // T-1107: the underlying pane opens its own stream (NSE:NIFTY) too; the main chart's stream is the option's
  const streams = await page.evaluate(() => (window as any).__miaSseUrls.filter((url: string) => url.includes('/api/zerodha/prices/stream')));
  expect(streams.map((url: string) => new URL(url, BASE_URL).searchParams.get('symbols'))).toContain('NFO:NIFTY26O1325200CE');
});

test('indices stay above collapsible ideas and trades; an option idea shows both charts inline', async ({page}) => {
  const requestedHistory: Array<{symbol: string | null; exchange: string | null}> = [];
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, requestedHistory);
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});

  const indices = page.locator('[data-rail="indices"]');
  const ideas = page.locator('[data-rail="ideas"]');
  const trades = page.locator('[data-rail="trades"]');
  await expect.poll(() => indices.evaluate(el => (el as HTMLDetailsElement).open)).toBe(true);
  await expect.poll(() => ideas.evaluate(el => (el as HTMLDetailsElement).open)).toBe(false);
  await expect.poll(() => trades.evaluate(el => (el as HTMLDetailsElement).open)).toBe(false);
  for (const [label, heading] of [['NIFTY 50', 'NIFTY 50'], ['Bank NIFTY', 'Bank NIFTY'], ['Fin NIFTY', 'Fin NIFTY'], ['Midcap NIFTY', 'Midcap NIFTY']]) {
    await indices.getByRole('button', {name: label, exact: true}).click();
    await expect(page.getByRole('heading', {name: heading, exact: true})).toBeVisible();
  }
  expect(await indices.evaluate(el => Boolean(el.compareDocumentPosition(document.querySelector('[data-rail="ideas"]')) & Node.DOCUMENT_POSITION_FOLLOWING))).toBeTruthy();
  expect(await ideas.evaluate(el => Boolean(el.compareDocumentPosition(document.querySelector('[data-rail="trades"]')) & Node.DOCUMENT_POSITION_FOLLOWING))).toBeTruthy();
  await ideas.locator(':scope > summary').click();

  const overlays = page.getByTestId('live-chart-overlay-menu');
  await overlays.locator('summary').click();
  const tradesToggle = overlays.getByRole('button', {name: 'My trades', exact: true});
  const ideasToggle = overlays.getByRole('button', {name: 'Ideas', exact: true});
  await expect(tradesToggle).toHaveAttribute('aria-pressed', 'true');
  await expect(ideasToggle).toHaveAttribute('aria-pressed', 'true');
  await tradesToggle.click();
  await expect(tradesToggle).toHaveAttribute('aria-pressed', 'false');
  await ideasToggle.click();
  await expect(ideasToggle).toHaveAttribute('aria-pressed', 'false');

  await page.locator('[data-rail="ideas"] button').filter({hasText: 'NIFTY 13th w OCT 25200 CE'}).click();
  const frame = page.getByTestId('live-chart-frame');
  const pair = frame.getByTestId('live-chart-pair');
  const underlyingPane = pair.getByTestId('live-chart-underlying-pane');
  const optionPane = pair.getByTestId('live-chart-option-pane');
  await expect(pair).toBeVisible();
  await expect(underlyingPane.getByRole('heading', {name: 'NIFTY · underlying'})).toBeVisible();
  await expect(optionPane.getByRole('heading', {name: 'NIFTY 13th w OCT 25200 CE (fixture) · suggested option'})).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect.poll(() => requestedHistory.some(x => x.symbol === 'NIFTY')).toBe(true);
  await expect.poll(() => requestedHistory.some(x => x.symbol === 'NIFTY26O1325200CE' && x.exchange === 'NFO')).toBe(true);

  const desktopUnderlying = await underlyingPane.boundingBox();
  const desktopOption = await optionPane.boundingBox();
  expect(desktopUnderlying).not.toBeNull();
  expect(desktopOption).not.toBeNull();
  expect(desktopOption!.y).toBeGreaterThanOrEqual(desktopUnderlying!.y + desktopUnderlying!.height - 1);
  expect(Math.abs(desktopOption!.x - desktopUnderlying!.x)).toBeLessThanOrEqual(1);
  expect(Math.abs(desktopOption!.width - desktopUnderlying!.width)).toBeLessThanOrEqual(1);

  await page.setViewportSize({width: 390, height: 844});
  const underlyingBox = await underlyingPane.boundingBox();
  const optionBox = await optionPane.boundingBox();
  expect(underlyingBox).not.toBeNull();
  expect(optionBox).not.toBeNull();
  expect(optionBox!.y).toBeGreaterThanOrEqual(underlyingBox!.y + underlyingBox!.height - 1);
  expect(optionBox!.x + optionBox!.width).toBeLessThanOrEqual(391);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

// T-1146 (owner 20 Oct: "changing time frame on one is not reflecting on both charts"): the second chart of a pair was
// hard-wired to 5-minute candles; it now follows the toolbar. Fails on the old code (only interval=5minute is requested).
test('T-1146 the second chart of a pair follows the toolbar timeframe', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  const requestedHistory: Array<{symbol: string | null; exchange: string | null; interval?: string | null}> = [];
  await mockBackends(page, requestedHistory);
  await page.goto('/chart');
  await page.locator('[data-rail="ideas"] > summary').click();
  await page.locator('[data-rail="ideas"] button').filter({hasText: 'NIFTY 13th w OCT 25200 CE'}).click();
  await expect(page.getByTestId('live-chart-option-pane')).toBeVisible({timeout: 60_000});
  const option = (interval: string) => requestedHistory.some(x => x.symbol === 'NIFTY26O1325200CE' && x.interval === interval);
  await expect.poll(() => option('5minute')).toBe(true);
  await page.getByTestId('live-chart-timeframe').selectOption('15minute');
  await expect.poll(() => option('15minute'), {message: 'the option chart re-reads 15-minute candles'}).toBe(true);
});

// T-1146 root cause: a focused level pinned the price scale (auto-scale off) and outlived the symbol it belonged to, so a
// premium level (~180) kept NIFTY's scale at 180 +/- 1.5 %. Fails on the old code: the focus survives the switch.
test('T-1146 switching symbol drops a focused level and gives the price scale back to auto-scale', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart');
  const indices = page.locator('[data-rail="indices"]');
  await expect(indices).toBeVisible({timeout: 60_000});
  await indices.getByRole('button', {name: 'NIFTY 50', exact: true}).click();
  const level = page.getByRole('button', {name: /Focus chart on PDH/});
  await expect(level).toBeVisible({timeout: 60_000});
  await level.click();
  const frame = page.getByTestId('live-chart-frame');
  await expect(frame).toHaveAttribute('data-focused-level', /PDH/);
  await indices.getByRole('button', {name: 'Bank NIFTY', exact: true}).click();
  await expect(frame).not.toHaveAttribute('data-focused-level', /.+/);
});

// 22 Oct night (release gate flake, root cause): the price pill and the Indicators menu appeared only when data arrived and
// pushed Show from x 764 to 1051 px, so a click during loading landed on another control. The toolbar holds still now.
test('the chart toolbar does not move when the data arrives', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart', {waitUntil: 'commit'});
  const summary = page.getByTestId('live-chart-overlay-menu').locator('summary');
  await summary.waitFor();
  const first = await summary.boundingBox();
  await expect(page.getByTestId('live-chart-last-price')).not.toHaveAttribute('data-age', 'loading');
  await expect(page.getByTestId('live-chart-indicators-menu')).toBeVisible();
  const loaded = await summary.boundingBox();
  // a 1 px row-height settle is allowed (cannot move a click off the control); the 287 px jump is not
  expect(Math.abs(loaded.x - first.x)).toBeLessThanOrEqual(2);
  expect(Math.abs(loaded.y - first.y)).toBeLessThanOrEqual(2);
});

// T-1147 (owner 20 Oct: scrolling back "fills up with session ... button to turn it off"): a Sessions switch in Show.
test('T-1147 the Show menu has a Sessions switch that is remembered', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart');
  const show = page.getByTestId('live-chart-overlay-menu');
  await show.locator('summary').click();
  const sessions = show.getByRole('button', {name: 'Sessions', exact: true});
  await expect(sessions).toHaveAttribute('aria-pressed', 'true');
  await sessions.click();
  await expect(sessions).toHaveAttribute('aria-pressed', 'false');
  await expect(show.locator('summary')).toContainText('1 off');
  await page.reload();
  await page.getByTestId('live-chart-overlay-menu').locator('summary').click();
  await expect(page.getByTestId('live-chart-overlay-menu').getByRole('button', {name: 'Sessions', exact: true})).toHaveAttribute('aria-pressed', 'false');
});

test('clicking a level focuses the chart price scale on that level', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart');
  const indices = page.locator('[data-rail="indices"]');
  await expect(indices).toBeVisible({timeout: 60_000});
  await indices.getByRole('button', {name: 'NIFTY 50', exact: true}).click();
  const level = page.getByRole('button', {name: /Focus chart on PDH/});
  await expect(level).toBeVisible({timeout: 60_000});
  const label = await level.getAttribute('aria-label');
  await level.click();
  await expect(page.getByTestId('live-chart-frame')).toHaveAttribute('data-focused-level', label!.replace('Focus chart on ', ''));
});

async function layout(page: Page) {
  return page.evaluate(() => {
    const box = (el: Element | null) => { const r = (el as HTMLElement).getBoundingClientRect(); return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, width: r.width, height: r.height}; };
    const root = document.querySelector('[data-testid="chart"]') as HTMLElement;
    const main = root.querySelector('section[aria-label="Chart"]') as HTMLElement;
    const toolbar = root.querySelector('[data-testid="live-chart-toolbar"]') as HTMLElement;
    const status = root.querySelector('[data-testid="live-chart-status"]') as HTMLElement | null;
    const frame = root.querySelector('[data-panes]') as HTMLElement;
    const grid = (root.querySelector('nav[aria-label="Symbols"]') as HTMLElement).parentElement as HTMLElement;
    const texts: Record<string, number> = {};
    for (const id of ['live-chart-legend', 'live-chart-readout', 'live-chart-tf-why', 'live-chart-about']) {
      const el = root.querySelector(`[data-testid="${id}"]`); if (el) texts[id] = box(el).top;
    }
    const tfReason = root.querySelector('[data-tf-reason]'); if (tfReason) texts['tf-reason'] = box(tfReason).top;
    const disclaimer = [...root.querySelectorAll('p')].find(p => /Research and monitoring only/.test(p.textContent || ''));
    if (disclaimer) texts.disclaimer = box(disclaimer).top;
    const scrollers = [document.documentElement, document.body, root, root.parentElement as HTMLElement]
      .filter(el => el.scrollHeight > el.clientHeight + 1).map(el => `${el.tagName}.${String(el.className).slice(0, 30)} ${el.scrollHeight}>${el.clientHeight}`);
    const wide: string[] = [];
    document.querySelectorAll('body *').forEach(el => {
      const e = el as HTMLElement, ox = getComputedStyle(e).overflowX;
      if ((ox === 'auto' || ox === 'scroll') && e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 0) wide.push(`${e.tagName}.${String(e.className).slice(0, 40)} ${e.scrollWidth}>${e.clientWidth}`);
    });
    let minFont = 99; const small: string[] = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const el = n.parentElement as HTMLElement;
      if (!n.textContent?.trim() || !el || el.closest('[data-panes]')) continue;
      const fs = parseFloat(getComputedStyle(el).fontSize);
      if (fs < minFont) minFont = fs;
      if (fs < 12) small.push(`${el.tagName} ${fs}px ${n.textContent.trim().slice(0, 30)}`);
    }
    return {rail: box(root.querySelector('nav[aria-label="Symbols"]')), context: box(root.querySelector('aside[aria-label="Context"]')),
      mainScroll: main.scrollHeight > main.clientHeight + 1 ? `${main.scrollHeight}>${main.clientHeight}` : '',   // T-1020
      grid: box(grid), toolbar: box(toolbar), status: status ? box(status) : null, frame: box(frame), root: box(root), texts, scrollers, wide, minFont, small,
      docWide: document.documentElement.scrollWidth > innerWidth + 1, vw: innerWidth};
  });
}

for (const [width, height] of [[1536, 730], [1673, 908], [1280, 720], [1920, 1080]] as const) {
  test(`T-610 Live chart at ${width}x${height}: wider side panels, chart under the toolbar, text below the chart, no scroll`, async ({page}, info) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/chart');
    await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
    await expect(page.getByTestId('live-chart-toolbar').getByRole('heading', {level: 2, name: /NIFTY 13th w OCT 25200 CE/})).toBeVisible({timeout: 30_000});
    await expect(page.getByTestId('live-chart-legend')).toContainText('closed', {timeout: 30_000});
    await page.addStyleTag({content: 'nextjs-portal { display: none !important; }'});   // dev-only error overlay
    await page.mouse.move(0, 0);
    await page.waitForTimeout(600);
    const shot = await page.screenshot();
    await info.attach(`live-chart-${width}`, {body: shot, contentType: 'image/png'});
    if (process.env.CHART_SHOTS) {
      const fs = await import('node:fs');
      fs.mkdirSync(process.env.CHART_SHOTS, {recursive: true});
      fs.writeFileSync(`${process.env.CHART_SHOTS}/${process.env.CHART_TAG || 'after'}-${width}x${height}.png`, shot);
    }
    const f = await layout(page);
    console.log(`T-610 ${width}x${height}`, JSON.stringify({rail: Math.round(f.rail.width), context: Math.round(f.context.width), chart: Math.round(f.frame.width),
      chartH: Math.round(f.frame.height), gap: Math.round(f.frame.top - f.toolbar.bottom), grid: Math.round(f.grid.width), scrollers: f.scrollers, minFont: f.minFont}));

    // the chart starts directly under its compact toolbar
    expect(f.frame.top - f.toolbar.bottom, 'toolbar bottom -> chart top (brief: ~60 px; the old layout had 52-96 px of text here)').toBeLessThanOrEqual(30);
    // T-1020 (owner 18 Oct, replaces the 9 Oct 'wider side panels' rule): the side panels took too much space; they stay
    // usable (rail >= 180 px, context >= 210 px) but at most 20% each, and the chart gets at least 60% of the width
    expect(f.rail.width).toBeGreaterThanOrEqual(180);
    expect(f.context.width).toBeGreaterThanOrEqual(210);
    for (const side of [f.rail, f.context]) expect(side.width / f.grid.width).toBeLessThanOrEqual(0.2);
    expect(f.frame.width / f.grid.width, 'the chart gets most of the width').toBeGreaterThanOrEqual(0.6);
    expect(f.frame.width, 'chart width').toBeGreaterThanOrEqual(600);
    expect(f.frame.height, 'chart height').toBeGreaterThanOrEqual(height >= 900 ? 480 : 280);
    if (width === 1536 && height === 730) {
      expect(f.toolbar.height, 'all chart controls share one compact row').toBeLessThanOrEqual(40);
      expect(f.status, 'T-1141: the chart repeats no status row (session, Kite and read-only are in the top bar)').toBeNull();
      expect(f.frame.height, 'laptop chart canvas is at least 470 px high').toBeGreaterThanOrEqual(470);
    }
    expect(f.frame.bottom, 'chart fits the screen').toBeLessThanOrEqual(height + 1);
    // T-1020 (owner 18 Oct): the chart column never shows its own scroll bar, and the controls fit one compact row
    expect(f.mainScroll, 'the chart column does not scroll').toBe('');
    if (width >= 1366) expect(f.toolbar.height, 'chart controls fit one row from 1366 px (the owner screen sizes)').toBeLessThanOrEqual(40);
    // every explanatory text block sits below the chart
    // T-1051 (owner 18 Oct: notes cut off in a tiny scroll strip): the timeframe reasons and the disclaimer fold into the
    // one-line 'About this chart' (t1051-chart-fixes opens it), so that line is what sits below the chart here
    for (const id of ['live-chart-legend', 'live-chart-readout', 'live-chart-about']) {
      expect(f.texts[id], `${id} rendered`).toBeDefined();
      expect(f.texts[id], `${id} below the chart`).toBeGreaterThanOrEqual(f.frame.bottom - 1);
    }
    // no page-level scroll, nothing wider than the viewport, fonts >= 12 px
    expect(f.scrollers, 'no page-level vertical scroll').toEqual([]);
    expect(f.docWide, 'document wider than the viewport').toBe(false);
    expect(f.wide, 'sideways scrollers').toEqual([]);
    expect(f.root.right).toBeLessThanOrEqual(f.vw + 1);
    expect(f.small, 'text below 12 px').toEqual([]);
  });
}

// T-618 visual regression: Live chart (chart v2) on this fixture (fixed clock, every backend mocked).
for (const [width, height] of VISUAL_SIZES) {
  test(`visual: option idea paired chart panes at ${width}x${height}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/chart');
    const ideas = page.locator('[data-rail="ideas"]');
    await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
    await expect.poll(() => ideas.evaluate(el => (el as HTMLDetailsElement).open)).toBe(false);
    await ideas.locator(':scope > summary').click();
    await page.locator('[data-rail="ideas"] button').filter({hasText: 'NIFTY 13th w OCT 25200 CE'}).click();
    const pair = page.getByTestId('live-chart-pair');
    const frame = page.getByTestId('live-chart-frame');
    await expect(pair).toBeVisible();
    const frameBox = await frame.boundingBox();
    const underlying = await pair.getByTestId('live-chart-underlying-pane').boundingBox();
    const option = await pair.getByTestId('live-chart-option-pane').boundingBox();
    expect(frameBox).not.toBeNull();
    expect(underlying).not.toBeNull();
    expect(option).not.toBeNull();
    expect(option!.y).toBeGreaterThanOrEqual(underlying!.y + underlying!.height - 1);
    expect(Math.abs(option!.x - underlying!.x)).toBeLessThanOrEqual(1);
    expect(Math.abs(option!.width - underlying!.width)).toBeLessThanOrEqual(1);
    expect(option!.y + option!.height).toBeLessThanOrEqual(frameBox!.y + frameBox!.height + 1);
    await expectScreen(page, `live-chart-option-pair-${width}x${height}`);
  });

  test(`visual: live chart at ${width}x${height}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/chart');
    await expect(page.getByTestId('live-chart-toolbar').getByRole('heading', {level: 2, name: /NIFTY 13th w OCT 25200 CE/})).toBeVisible({timeout: 60_000});
    await expect(page.getByTestId('live-chart-legend')).toContainText('closed', {timeout: 30_000});
    await expectScreen(page, `live-chart-${width}x${height}`);
  });
}

// T-800 (owner 15 Oct 14:25 screenshot): opening the VWAP "why?" note in the context panel made the panel scroll
// sideways (a 320 px note anchored to a right-hand button overflowed it) and hid the left part of every card.
for (const [width, height] of [[1720, 800], [1366, 768], [1280, 720]] as const) {
  test(`a why? note in the side panel never overflows it at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(AT));
    await mockBackends(page);
    await page.goto('/chart');
    // T-1142: the indicator and level-group notes moved from the side panel into the toolbar menus; every place that
    // holds a why? note is checked: the side panel and both menus (a note never pushes its box sideways)
    await expect(page.locator('aside[data-side="context"]')).toBeVisible();
    // 22 Oct gate (2 in 24 runs): the side panel was checked while the chart data was still arriving; the late cards
    // pushed the ⓘ below the viewport (top 819 px at 720-768 px high) between the scroll and the hit test. Wait for the
    // loaded chart, as the visual test does, so the panel layout is final before any note is opened.
    await expect(page.getByTestId('live-chart-legend')).toContainText('closed', {timeout: 30_000});
    let total = 0;
    for (const where of ['aside', 'indicators', 'levels']) {
      if (where !== 'aside') await page.getByTestId(`live-chart-${where}-menu`).locator('summary').click();
      const context = where === 'aside' ? page.locator('aside[data-side="context"]') : page.getByTestId(`live-chart-${where}-menu`).locator(':scope > div');
      const buttons = context.getByRole('button', {name: /^why\? /});
      const count = await buttons.count();
      total += count;
      for (let i = 0; i < count; i += 1) {
        const button = buttons.nth(i);
        await button.scrollIntoViewIfNeeded();
        await button.click();
        const note = context.getByRole('note');
        await expect(note).toBeVisible();
        const fit = await context.evaluate(el => {
          const box = el.getBoundingClientRect(), n = el.querySelector('[role="note"]')!.getBoundingClientRect();
          return {sideways: el.scrollWidth - el.clientWidth, scrolledLeft: el.scrollLeft, noteLeft: n.left - box.left, noteRight: box.right - n.right,
            inView: n.left >= 0 && n.right <= innerWidth};
        });
        expect(fit, `${where} note ${i} of ${count}`).toEqual(expect.objectContaining({sideways: 0, scrolledLeft: 0, inView: true}));
        expect(fit.noteLeft).toBeGreaterThanOrEqual(0);
        expect(fit.noteRight).toBeGreaterThanOrEqual(0);
        // T-1142: the ⓘ is the element under its own centre (the chart's z-index 50 pane separators once covered it)
        expect(await button.evaluate(b => { const r = b.getBoundingClientRect(); return b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }), `${where} why ${i} is clickable`).toBe(true);
        await button.click();   // close it again
      }
      if (where !== 'aside') await page.getByTestId(`live-chart-${where}-menu`).locator('summary').click();
    }
    expect(total).toBeGreaterThan(2);
  });
}

// T-840 (owner 16 Oct, live: "JSWSTEEL OCT 1220 CE · suggested option — Chart unavailable: timed out"): one candle read
// can need two Kite pages through Insight (3-5 s each in session), past the 8 s browser default. A 9.5 s answer now draws.
test('T-840 a slow option candle read still draws the suggested-option chart', async ({page}) => {
  test.setTimeout(60_000);
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.route('**/mia-backend/server/zerodha/candles/history*', async route => {   // registered last: wins
    const symbol = new URL(route.request().url()).searchParams.get('symbol') || 'NIFTY';
    const option = /\d(CE|PE)$/.test(symbol);
    if (option) await new Promise(resolve => setTimeout(resolve, 9_500));
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({symbol, source: 'fixture',
      is_index: !option && symbol.includes('NIFTY'), candles: option ? candles(112, 1.2) : candles(25080, 9), levels: {}})});
  });
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  const ideas = page.locator('[data-rail="ideas"]');
  if (!(await ideas.evaluate(el => (el as HTMLDetailsElement).open))) await ideas.locator(':scope > summary').click();
  await page.locator('[data-rail="ideas"] button').filter({hasText: 'NIFTY 13th w OCT 25200 CE'}).click();
  const optionPane = page.getByTestId('live-chart-option-pane');
  await expect(optionPane.getByTestId('option-pane-meta')).toContainText('fixture', {timeout: 20_000});
  await expect(optionPane).not.toContainText('timed out');
});

// T-843 (owner 16 Oct: "my trades are not showing two charts as requested"): an option trade opens its premium chart
// (with its levels) and its underlying below. T-844 ("it keeps showing me one candle for few mins"): while the history
// read is slow the page says it is loading, never "No candles in this window".
test('T-843/T-844 an option trade opens premium + underlying; a slow history read says loading', async ({page}) => {
  test.setTimeout(60_000);
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  let slow = true;
  await page.route('**/mia-backend/server/zerodha/candles/history*', async route => {   // registered last: wins
    const symbol = new URL(route.request().url()).searchParams.get('symbol') || 'NIFTY';
    const option = /\d(CE|PE)$/.test(symbol);
    if (option && slow) await new Promise(resolve => setTimeout(resolve, 4_000));
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({symbol, source: 'fixture',
      is_index: !option && symbol.includes('NIFTY'), candles: option ? candles(112, 1.2) : candles(25080, 9), levels: {}})});
  });
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  const trades = page.locator('[data-rail="trades"]');
  if (!(await trades.evaluate(el => (el as HTMLDetailsElement).open))) await trades.locator(':scope > summary').click();
  await trades.locator('button').filter({hasText: 'NIFTY 13th w OCT 25200 CE'}).first().click();
  const empty = page.getByTestId('live-chart-empty');
  await expect(empty).toContainText('Loading candle history');
  await expect(page.getByText(/No candles in this window/)).toHaveCount(0);
  const pair = page.getByTestId('live-chart-trade-pair');
  await expect(pair).toBeVisible({timeout: 20_000});
  await expect(pair.getByTestId('live-chart-trade-premium-pane')).toContainText('premium (your levels)');
  await expect(pair.getByTestId('live-chart-trade-underlying-pane').getByRole('heading', {name: 'NIFTY · underlying'})).toBeVisible();
  await expect(empty).toHaveCount(0, {timeout: 20_000});   // the history arrived
});

// T-853 (owner 16 Oct: "indicators or levels are only getting applied to options chart not on underlying"): the trade's
// underlying chart draws the switched-on indicators and levels too.
test('T-853 the underlying chart of a trade shows indicators and levels', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  const trades = page.locator('[data-rail="trades"]');
  if (!(await trades.evaluate(el => (el as HTMLDetailsElement).open))) await trades.locator(':scope > summary').click();
  await trades.locator('button').filter({hasText: 'NIFTY 13th w OCT 25200 CE'}).first().click();
  const under = page.getByTestId('live-chart-trade-underlying-pane');
  await expect(under).toBeVisible({timeout: 20_000});
  await expect.poll(async () => Number(await under.getAttribute('data-overlays'))).toBeGreaterThan(0);
  await expect.poll(async () => Number(await under.getAttribute('data-levels'))).toBeGreaterThan(0);   // fixture PDH / PDL
});

// T-1107 (owner 19 Oct: "underlying charts are not loading on ws, taking time to refresh"): the underlying pane only
// re-read history every 60 s; it now follows the same Kite WebSocket stream as the main chart.
test('T-1107 the underlying chart of a trade follows live ticks', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page);
  await page.addInitScript(at => {   // after mockBackends' default: a fresh NIFTY tick on the stream (SIMULATED)
    (window as any).__miaPriceStreamFixture = {packet: {source: 'KITE_WEBSOCKET', ws: {connected: true},
      prices: [{symbol: 'NIFTY', exchange: 'NSE', ltp: 25123.45, priceAt: at, ageSeconds: 0}]}};
  }, new Date(AT).toISOString());
  await page.goto('/chart');
  await expect(page.getByTestId('chart')).toBeVisible({timeout: 60_000});
  const trades = page.locator('[data-rail="trades"]');
  if (!(await trades.evaluate(el => (el as HTMLDetailsElement).open))) await trades.locator(':scope > summary').click();
  await trades.locator('button').filter({hasText: 'NIFTY 13th w OCT 25200 CE'}).first().click();
  const under = page.getByTestId('live-chart-trade-underlying-pane');
  await expect(under).toBeVisible({timeout: 20_000});
  await expect(under.getByTestId('option-pane-meta')).toContainText('LIVE · Kite WebSocket');
  await expect(under).toHaveAttribute('data-live-candle', /\d+/);
});
