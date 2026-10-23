// T-610 / T-1403 P8: the SIMULATED Charts fixtures (trades, journal, ideas, candles, price stream) shared by the chart
// specs (t610-live-chart-layout, t1394-charts). Every backend request is answered here; anything unmocked fails closed.
import type {Page} from '@playwright/test';
import {BASE_URL} from './env';

export const AT = '2026-10-08T11:41:58+05:30';   // Thursday 8 Oct 2026, a CAS-era trading day, mid-session
export const D = '2026-10-08';
export const sec = (hms: string) => Math.floor(Date.parse(`${D}T${hms}+05:30`) / 1000);
export const iso = (hms: string) => new Date(sec(hms) * 1000).toISOString();
export const BEFORE = {rail: 240, context: 280};   // px at every width >= 1181 before T-610 (fixed grid columns)

export function candles(base: number, step: number) {   // 5-minute candles 09:15 -> 11:40, a gentle zig-zag (SIMULATED)
  const out = [];
  for (let t = sec('09:15:00'), i = 0; t <= sec('11:40:00'); t += 300, i += 1) {
    const c = base + i * step * 0.4 + (i % 3 === 0 ? -step : step) * 0.8;
    out.push({time: t, open: +(c - step * 0.5).toFixed(2), high: +(c + step).toFixed(2), low: +(c - step).toFixed(2), close: +c.toFixed(2), volume: 1000 + i * 37});
  }
  return out;
}
export const leg = (id: string, name: string, ts: string, qty: number, status: 'OPEN' | 'CLOSED', opened: string, pnl: number) => ({
  id, tradingsymbol: ts, display_name: `${name} (fixture)`, underlying: 'NIFTY', kind: 'OPTION', option_type: name.endsWith('CE') ? 'CE' : 'PE',
  expiry: '2026-10-13', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: qty, status, avg_price: 118.6, avg_basis: 'FILLS_FIFO_V1',
  anchor_entry: 118.2, opened_at: iso(opened), opened_at_basis: 'FIRST_FILL', pnl, realised: status === 'CLOSED' ? pnl : 0, ltp: 121.4,
  entry_price: 118.6, exit_price: status === 'CLOSED' ? 121 : null, closed_at: status === 'CLOSED' ? iso('11:30:00') : null,
  levels: {status: 'AVAILABLE', stop: 108, current_stop: 112, targets: [131.6, 140], underlying_invalidation: 25110},
});
export const POSITIONS = [
  leg('P1', 'NIFTY 13th w OCT 25200 CE', 'NIFTY26O1325200CE', 130, 'OPEN', '11:12:04', 360),
  leg('P2', 'NIFTY 13th w OCT 25100 PE', 'NIFTY26O1325100PE', 65, 'CLOSED', '10:05:00', -210),
  leg('P3', 'NIFTY 13th w OCT 25300 CE', 'NIFTY26O1325300CE', 65, 'CLOSED', '09:41:00', 145),
  leg('P4', 'NIFTY 13th w OCT 25000 PE', 'NIFTY26O1325000PE', 130, 'CLOSED', '09:30:00', -95),
];
export const JOURNAL = {status: 'AVAILABLE', as_of: iso('11:41:00'), items: [
  {trade_id: 't1', order_id: 'o1', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 65, price: 118.2, at: iso('11:12:04')},
  {trade_id: 't2', order_id: 'o2', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 65, price: 119.0, at: iso('11:31:40')},
]};
export const IDEAS = [{idea_id: 'I1', symbol: 'HDFCBANK', kind: 'EQUITY', status: 'PENDING', opened_session: D}, {idea_id: 'I2', symbol: 'NIFTY', underlying: 'NIFTY', kind: 'OPTION', status: 'ACTIVE', opened_session: D,
  entry_at: iso('11:35:00'), contract: {display_name: 'NIFTY 13th w OCT 25200 CE (fixture)', tradingsymbol: 'NIFTY26O1325200CE', exchange: 'NFO'}, underlying_invalidation: 25110},
{idea_id: 'I3', symbol: 'RELIANCE', kind: 'EQUITY', status: 'APPROACHING', opened_session: D, events: [{type: 'APPROACHING', at: iso('11:30:00')}]},
{idea_id: 'I4', symbol: 'DABUR', kind: 'EQUITY', status: 'WATCH_ONLY', opened_session: D, events: [{type: 'WATCHLIST', at: iso('11:20:00')}]},
{idea_id: 'YESTERDAY', symbol: 'OLDWATCH', kind: 'EQUITY', status: 'WATCH_ONLY', opened_session: '2026-10-07',
  events: [{type: 'WATCHLIST', at: new Date(Date.parse('2026-10-07T11:20:00+05:30')).toISOString()}]}];

export async function mockBackends(page: Page, requestedHistory: Array<{symbol: string | null; exchange: string | null; interval?: string | null}> = []) {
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
