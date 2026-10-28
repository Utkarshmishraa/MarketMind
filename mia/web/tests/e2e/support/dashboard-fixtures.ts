// Dashboard fixtures shared by t552 and t1181 (moved out of t552: a spec must not import another spec).
// SIMULATED payloads only; a catch-all refuses anything unmocked.
import {expect, type Page} from '@playwright/test';
import {BASE_URL} from './env';

// T-1765 (owner 24 Oct: "keep [heatmap] in center and other cards can be moved around to provide the space required"):
// beside the centred heatmap a desktop grid has room for a few side cards; the rest are listed under "More" (one click,
// never lost). Specs check a moved card as listed there and test its internals where it is drawn: the narrow 2-column
// window, where the heatmap cannot be centred and the cards keep the old reading order (t1643).
// T-2116: the alerts rail no longer takes 280 px beside the page, so the 2-column window is the narrowest non-phone width
// (layout.json bp.phone.maxWidth + 1; 851 gave the page 571 px before, 3 columns now)
export const ALL_CARDS_VIEWPORT = {width: 780, height: 900} as const;
const CARD_TITLES: Record<string, RegExp> = {n50: /NIFTY 50 today/, bank: /NIFTY BANK today/, breadth: /Breadth/,
  sectors: /Sectors · /, moves: /Biggest moves/, news: /Market news/, heat: /heatmap/, plan: /Levels to watch/};
async function moreList(page: Page) {
  const more = page.locator('[data-card="more"] .ui-card-more-list');
  return (await more.count()) ? more.innerText() : '';
}
/** Each card is drawn on the grid or listed under More. */
export async function expectDrawnOrInMore(page: Page, ids: string[]) {
  const drawn = await page.locator('.ui-grid > .ui-card').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
  const more = await moreList(page);
  for (const id of ids) expect(drawn.includes(id) || CARD_TITLES[id].test(more), `${id} is drawn or listed under More (${drawn.join(', ')} | ${more})`).toBe(true);
}
/** Each card is off the grid and listed under More. */
export async function expectInMore(page: Page, ids: string[]) {
  for (const id of ids) {
    await expect(page.locator(`.ui-grid > [data-card="${id}"]`), `${id} moved off the grid`).toHaveCount(0);
    // gate fd8f5f10: read once straight after a resize, the More card was not drawn yet (""); wait for the re-layout
    await expect.poll(() => moreList(page), {message: `${id} is listed under More`}).toMatch(CARD_TITLES[id]);
  }
}

export const AT = '2026-10-08T11:41:58+05:30';   // Thursday 8 Oct 2026, a CAS-era trading day, mid-session
export const BRIEF_AT = '2026-10-08T09:09:00+05:30';
export const SECTORS: Record<string, string[]> = {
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
export const MEMBERS = Object.entries(SECTORS).flatMap(([sector, symbols]) => symbols.map(symbol => ({symbol, name: `${symbol} Ltd. (fixture)`, sector, provider_symbol: `NSE:${symbol}`})));
export const change = (symbol: string) => { let h = 0; for (const c of symbol) h = (h * 31 + c.charCodeAt(0)) % 997; return Number(((h / 997) * 6 - 3.1).toFixed(2)); };
export const idx = (symbol: string, last: number, chg: number, pct: number, open: number, high: number, low: number, prev: number) =>
  ({symbol, name: symbol, last, change: chg, percent_change: pct, open, high, low, previous_close: prev, timestamp: AT});
export const INDICES = {source: 'KITE_LIVE', orchestrator: {status: 'VALID', observed_at: AT}, indices: [
  idx('NIFTY', 25184.3, 104.7, 0.42, 25090, 25201, 25061, 25079.6),
  idx('BANKNIFTY', 56412.1, -101.6, -0.18, 56450, 56598.4, 56301.2, 56513.7),
  idx('FINNIFTY', 26655.4, 36.2, 0.14, 26610, 26702.9, 26590.1, 26619.2),
  idx('MIDCPNIFTY', 13562.75, -168.45, -1.23, 13707.35, 13754.8, 13527.75, 13731.2),
], vix: {current: 13.12, change: -0.28, percent_change: -2.09}, breadth: {advances: 31, declines: 18, ratio: 1.72, constituents_quoted: 49}};
export const option = (id: string, price: number, ask: number) => ({event_id: id, segment: 'FNO', payload: {price, contract: {display_name: `${id} 1420 CE (fixture)`}},
  liquidity: {ask, as_of: AT}, risk_gate: {checks: [{name: 'premium_chase', limit: 10, status: 'PASS'}]}});
export const MONITOR = {as_of: AT, counts: {queue: 3, active: 1, waiting: 2},
  queue: {items: [option('RELIANCE', 31.2, 30.1), option('HDFCBANK', 10, 11.28), option('SBIN', 5, 5)]},
  alerts: [{event_id: 'a1', tier: 'critical', name: 'BANKNIFTY 56500 PE (fixture)'}, {event_id: 'a3', tier: 'info'}],
  active: [{display_name: 'NIFTY 25200 CE (fixture)', stop: 80, current_stop: 85, closing: false}],
  closed_today: {day: {trades: 2, closed_net: -331.96, closed_gross: -200, costs: 131.96, unrealised: 356.75, open_legs: 1,
    // T-2113: the Tracker's one day net (closed + open at the latest price - charges paid today)
    day_net: {value: -331.96, realised: -200, unrealised: 356.75, charges: 488.71, charges_closed: 131.96, charges_open: 356.75, legs: 3, open_legs: 1,
      state: 'LIVE', stale: false, as_of: AT, label: 'live', source: 'Trade Tracker fills (fixture)'}}, items: [
    {id: 'DASH-C1', gross_since_entry: -500, gross_since_entry_basis: 'FIFO fills, before charges', charges_since_entry: 100,
      charges_since_entry_basis: 'costs.yaml', net_since_entry: -600, net_since_entry_basis: 'gross − charges',
      pnl_today: -500, pnl_today_basis: 'exit-day FIFO fills', charges_today: 100, charges_today_basis: 'today orders', net_today: -600, net_today_basis: 'gross − charges'},
    {id: 'DASH-C2', gross_since_entry: 300, gross_since_entry_basis: 'FIFO fills, before charges', charges_since_entry: 31.96,
      charges_since_entry_basis: 'costs.yaml', net_since_entry: 268.04, net_since_entry_basis: 'gross − charges',
      pnl_today: 300, pnl_today_basis: 'exit-day FIFO fills', charges_today: 31.96, charges_today_basis: 'today orders', net_today: 268.04, net_today_basis: 'gross − charges'},
  ]}};

export const PREMARKET_PLAN = {
  schema: 'premarket_plan/1', as_of: BRIEF_AT, rebuilding: false,
  morning_brief: {
    bias: {value: 'RANGE', source: 'Orchestrator regime snapshot', as_of: BRIEF_AT, stale: false},
    levels: {
      above: {text: 'above 25,250 -> next 25,300 / 25,400', trigger: {text: '25,250', source: 'Kite daily candle', as_of: BRIEF_AT, stale: false},
        next: [{text: '25,300', source: 'Insight OI resistance', as_of: BRIEF_AT, stale: false}, {text: '25,400', source: 'Insight max pain', as_of: BRIEF_AT, stale: false}]},
      below: {text: 'below 25,000 -> next 24,900', trigger: {text: '25,000', source: 'Kite daily candle', as_of: BRIEF_AT, stale: false},
        next: [{text: '24,900', source: 'Insight OI support', as_of: BRIEF_AT, stale: false}]},
    },
    india_vix: {value: 13.12, source: 'Insight index snapshot', as_of: BRIEF_AT, stale: true},
    pcr: {value: null, reason: 'option data not published yet'},
    events: {items: [{kind: 'POLICY', label: 'RBI policy', symbols: []}], source: 'config/event_calendar.yaml', as_of: BRIEF_AT},
    fno_ban: {items: [], source: 'F&O ban list · 8 Oct 2026', as_of: BRIEF_AT},
    yesterday: {session: '2026-10-07', counts: {t1_before_stop: 2, stop_first: 1}, total_r: 1.5, wins: 2, losses: 1,
      source: 'Orchestrator session outcomes', as_of: BRIEF_AT},
  },
  evening_recap: {visible: false, session: '2026-10-08', ideas: null, hits: null, stops: null, total_r: null, biggest_mover: null,
    source: 'Orchestrator session outcomes', as_of: null, reasons: {summary: 'today’s outcomes are not available before the close'}},
};

export async function mockBackends(page: Page, monitor = MONITOR, plan?: typeof PREMARKET_PLAN, quoteAt = AT) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {   // refuse everything not mocked below (registered first, so specific routes win)
    const u = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && !u.pathname.startsWith('/api/')) return route.continue();
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/server/broker/kite/dashboard/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/indices')) return route.fulfill(json({indices: ['NIFTY 50', 'NIFTY BANK', 'NIFTY NEXT 50', 'NIFTY 100'].map(s => ({symbol: s, provider_symbol: `NSE:${s}`, has_members: true}))}));
    if (url.pathname.endsWith('/members')) return route.fulfill(json({status: 'AVAILABLE', source: 'fixture', members: MEMBERS}));
    return route.fulfill(json({quotes: url.searchParams.getAll('symbols').map(instrument => {
      const symbol = instrument.replace('NSE:', '');
      return {instrument, last_price: 1000 + symbol.length * 137, change_pct: change(symbol), status: symbol === 'WIPRO' ? 'STALE' : 'VALID', timestamp: quoteAt};
    })}));
  });
  await page.route('**/mia-backend/orchestrator/api/market/indices*', route => route.fulfill(json(INDICES)));
  // T-1017: the day line of each index tile (fixture 5-minute closes, deterministic)
  await page.route('**/mia-backend/server/zerodha/candles/history*', route => {
    const sym = new URL(route.request().url()).searchParams.get('symbol') || '';
    const row = INDICES.indices.find(r => r.symbol === sym);
    const base = row ? row.previous_close : 100, end = row ? row.last : 100;
    return route.fulfill(json({candles: Array.from({length: 30}, (_, i) => ({time: 1759896000 + i * 300,
      close: Number((base + (end - base) * (i / 29) + Math.sin(i / 3) * (Math.abs(end - base) * 0.2)).toFixed(2))}))}));
  });
  await page.route('**/mia-backend/orchestrator/api/orchestrator/monitor*', route => {
    const url = new URL(route.request().url());
    if (url.searchParams.get('view') === 'alerts') return route.fulfill({
      ...json({...monitor, view: 'alerts'}), headers: {'ETag': '"alerts-fixture-v1"'},
    });
    return route.fulfill(json(monitor));
  });
  if (plan) await page.route('**/mia-backend/orchestrator/api/orchestrator/premarket-plan*', route => route.fulfill(json(plan)));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/acks*', route => route.fulfill(json({acks: []})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-budget*', route => route.fulfill(json({daily_budget_rupees: null, one_r: null, confirmed: false, equity: 300000, live_cash: 152340.5})));   // T-882 facts-only shape
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({daily_budget: null, one_r: null, used: 2210.4, open_risk: 2210.4, used_pct: null})));   // T-882 facts-only shape
  await page.route('**/mia-backend/server/session/today*', route => route.fulfill(json({checks: [
    {name: 'Zerodha session', status: 'PASS'}, {name: 'Services', status: 'PASS'}, {name: 'Market data', status: 'PASS'},
    {name: 'Orchestrator', status: 'PASS'}, {name: 'Tracker sync', status: 'PASS'}, {name: 'Alerts', status: 'WARN'}]})));
}
