import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';

// T-607 (user 9 Oct ~18:45, live: "width/height cut at the bottom and a horizontal scroll visible"). Personal trades at
// the live laptop's 125%-scaled viewport (1536x730), 1366x768, 1673x908 and 1280x720: the trade list and the trade file
// each get >= 60% of the viewport height, the document is never wider than the viewport, the page does not scroll, and
// the shared shell header is ONE row from 1280 px (on every page). SIMULATED payloads only: every backend request is
// answered here (a catch-all refuses anything unmocked), so no live market data and no live personal P&L is read or
// captured. The clock is fixed to a trading-day session time. Run against a server built from this checkout, e.g.
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t607   (the gate: bash scripts/client-e2e.sh)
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
  // a fresh stream tick: the Tracker's state word is "live" (T-1720: the page shows that word, never its own)
  realised: 0, pnl_pct: 1.46, opened_at: at('09:51:00'), price_source: 'KITE_WS_TICK', price_state: 'live', price_at: at('11:41:50'),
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
  await page.route('**/api/tracker/analytics?*', route => route.fulfill(json({
    period: {from: today, to: today}, coverage: {trades: 1, sessions: 1},
    overview: {net_pnl: {value: 2930.5, n: 1}, win_rate: {value: 1, n: 1}, charges: {value: 69.5, n: 1}},
    equity: [{date: today, net: 2930.5, cumulative: 2930.5, drawdown: 0}], calendar: [], fixes: [], behaviour: [],
    limitations: ['SIMULATED test fixture; small sample.'],
  })));
  // shell status: a calm session, or every warning at once (unverified calendar, Kite expired, a remote data source)
  await page.route('**/mia-backend/orchestrator/api/orchestrator/session/mode*', route => route.fulfill(warn
    ? json({detail: 'down'}, 503)
    : json({mode: 'LIVE', session: 'ACTIVE', trading_day: true, calendar_verified: true, label: 'LIVE', closes_in_seconds: 13_000})));
  await page.route('**/broker/kite/status*', route => route.fulfill(json(warn ? {connected: false, hasCredentials: true, tokenExpired: true} : {connected: true, hasCredentials: true})));
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json({indices: [{symbol: 'NIFTY', timestamp: new Date(NOW.getTime() - 3000).toISOString()}]})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/settings-overview*', route => route.fulfill(json({settings: [
    {id: 'rules.trading_mode', value: 'SHADOW', display: 'SHADOW'}]})));
}

async function open(page: Page, width: number, height: number, path = '/personal-trades', status: Status = 'calm') {
  await page.setViewportSize({width, height});
  await page.clock.setFixedTime(NOW);
  await mockBackends(page, status);
  await page.goto(path);
  await page.addStyleTag({content: 'nextjs-portal { display: none !important; }'});   // dev-only error overlay
}

// T-1394 port (spec 6.3): Performance is a view of Trades › History (header tab History, then the "Performance" view
// button); the realised node is the KPI "Net today" of the strip. Kept: switching views keeps the shell viewport,
// desktop canvas and the same KPI node/figure at the same place. Phone content grows naturally (T-2086); its final
// cards stay reachable through the page scroller. No sideways scroll; switching back restores the selected trade cards.
for (const [width, height] of [[390, 844], [1366, 768], [1673, 908]]) {
  test(`T-1018 FUNCTIONAL and UX: stable tab geometry and realised node at ${width}`, async ({page}) => {
    await open(page, width, height, '/personal-trades?tab=history');
    const root = page.getByTestId('pt-page');
    const realised = page.locator('[data-kpi="net"]');
    await expect(realised).toBeVisible({timeout: 30_000});
    await expect(realised.locator('.ui-kpi-value')).not.toHaveText('…');
    const original = await realised.elementHandle();
    const before = await root.boundingBox();
    const shell = page.locator('#shell-content');
    const shellBefore = await shell.boundingBox();
    const netBefore = await realised.locator('.ui-kpi-value').innerText();
    // the KPI's box relative to the page root: on a phone the shell's content box scrolls to reach the view buttons under
    // the list column, so viewport coordinates move with that scroll; its place in the page must not
    const pageBox = () => realised.evaluate(el => { const r = el.getBoundingClientRect(), o = el.closest('[data-testid="pt-page"]')!.getBoundingClientRect();
      return {x: Math.round(r.x - o.x), y: Math.round(r.y - o.y), width: Math.round(r.width), height: Math.round(r.height)}; });
    const stripBefore = await pageBox();
    const views = page.getByTestId('history-views');
    await views.getByRole('button', {name: 'Performance', exact: true}).click();
    await expect(root).toHaveAttribute('data-view', 'performance');
    await expect(page.getByTestId('coverage')).toContainText('1 closed');
    await expect(realised).toBeVisible();
    expect(await realised.evaluate((node, old) => node === old, original)).toBe(true);
    const after = await root.boundingBox();
    expect(after!.width).toBeCloseTo(before!.width, 0);
    // Desktop keeps its bounded canvas; phone views have different natural content heights.
    if (width >= 780) expect(after!.height).toBeCloseTo(before!.height, 0);
    const shellAfter = await shell.boundingBox();
    for (const dimension of ['x', 'y', 'width', 'height'] as const) {
      expect(shellAfter![dimension], `the shell viewport keeps its ${dimension} across views`).toBeCloseTo(shellBefore![dimension], 0);
    }
    await expect(realised.locator('.ui-kpi-value')).toHaveText(netBefore);
    expect(after!.x).toBeCloseTo(before!.x, 0);
    // on a phone the content scrolls to reach the view buttons, so only the place across and the size must stay
    const stripAfter = await pageBox();
    expect(width < 780 ? {...stripAfter, y: 0} : stripAfter).toEqual(width < 780 ? {...stripBefore, y: 0} : stripBefore);
    await expect(views.getByRole('button', {name: 'Selected trade', exact: true})).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (width < 780) {
      await shell.evaluate(n => { n.scrollTop = n.scrollHeight; });
      await expect(root.getByTestId('trades-day-review'), 'the final Performance review card is reachable by scrolling the page').toBeInViewport();
      expect(await shell.evaluate(n => n.scrollWidth <= n.clientWidth)).toBe(true);
    }
    await views.getByRole('button', {name: 'Selected trade', exact: true}).click();
    await expect(root.locator('.ui-grid')).toBeVisible();
    await expect(realised.locator('.ui-kpi-value')).toHaveText(netBefore);
    if (width < 780) {
      await shell.evaluate(n => { n.scrollTop = n.scrollHeight; });
      await expect(root.locator('.ui-grid .ui-card').last(), 'the last selected-trade card remains reachable after returning').toBeInViewport();
    }
    expect(await realised.evaluate((node, old) => node === old, original)).toBe(true);
  });
}
