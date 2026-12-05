// T-610 / T-1403 P8: the SIMULATED Charts fixtures (trades, journal, ideas, candles, price stream) shared by the chart
// specs (t610-live-chart-layout, t1394-charts). Every backend request is answered here; anything unmocked fails closed.
import {type Page} from '@playwright/test';
import {mockShell} from './shell-fixtures';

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
  // T-1529: the Tracker's one level block, carried by every leg (open or closed); the chart's core / YOUR lines read only it
  // T-2050 / T-2376: the stop in force the Tracker decided (here core's rule stop; no plan or GTT stop of yours)
  level_sources: {mia: {source: 'MIA_RULE', status: 'AVAILABLE', initial_stop: 108, stop: 112, trailed: true, targets: [131.6, 140]},
    yours: {source: 'BROKER_GTT', gtt_stop: null, gtt_target: null, own_stop: null}, in_force: {source: 'MIA_RULE', stop: 112}},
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
  // T-3272: the page opens on the chart this browser looked at last: the open leg P1 (a spec that asks for another
  // chart sets its own link or clears it)
  await page.addInitScript(() => {
    if (!localStorage.getItem('marketmind.chart.last.v1')) localStorage.setItem('marketmind.chart.last.v1', JSON.stringify({kind: 'trade', id: 'P1',
      key: 'trade:P1', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', label: 'NIFTY 13th w OCT 25200 CE (fixture) · exp Tue 13 Oct'}));
  });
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
          if (fixture && this.url.includes('/zerodha/prices/stream')) {
            // T-1452: `packets` replays a recorded tape in order; `packet` is one packet
            for (const packet of fixture.packets || [fixture.packet]) this.onmessage?.({data: JSON.stringify(packet)} as MessageEvent);
          }
        });
      }
      close() { this.readyState = 2; }
    }
    Object.defineProperty(window, 'EventSource', {configurable: true, writable: true, value: FixtureEventSource});
  });
  // the shell's reads (Market & status panel, Alert box) are answered by the shell fixtures so the page and its baselines show
  // fixture data, not "not readable yet"; everything else not mocked below is refused (registered first, specific routes win)
  await mockShell(page, {});
  await page.route('**/api/trades/personal/positions*', route => route.fulfill(json({items: POSITIONS})));
  await page.route('**/api/ideas/events', route => route.fulfill({status: 200, contentType: 'text/event-stream', body: ': connected\n\n'}));
  const history = (symbol: string) => {
    const option = /\d(CE|PE)$/.test(symbol);
    return {symbol, source: 'fixture', is_index: !option && symbol.includes('NIFTY'),
      candles: option ? candles(112, 1.2) : candles(25080, 9), levels: option ? {} : {pdh: 25201, pdl: 25061}};
  };
  await page.route('**/api/broker/zerodha/candles/history*', route => {
    const query = new URL(route.request().url()).searchParams;
    const symbol = query.get('symbol') || 'NIFTY';
    requestedHistory.push({symbol: query.get('symbol'), exchange: query.get('exchange'), interval: query.get('interval')});
    return route.fulfill(json(history(symbol)));
  });
  // T-3272: the Charts page's one chart view read (candles, the pair's underlying, the ideas on it, the fills on /mine)
  await page.route(url => /\/api\/broker\/zerodha\/chart\/view(\/mine)?$/.test(url.pathname), route => {
    const url = new URL(route.request().url());
    const q = url.searchParams;
    const symbol = q.get('symbol') || 'NIFTY', under = q.get('underlying') || '';
    requestedHistory.push({symbol, exchange: q.get('exchange'), interval: q.get('interval')});
    if (under) requestedHistory.push({symbol: under, exchange: q.get('underlying_exchange'), interval: q.get('interval')});
    const names = new Set([symbol, under].filter(Boolean));
    const ideas = IDEAS.filter((i: any) => names.has(String(i.symbol || i.underlying || '').toUpperCase()) || names.has(String(i.contract?.tradingsymbol || '').toUpperCase()));
    const mine = url.pathname.endsWith('/mine');
    return route.fulfill(json({symbol, chart: {...history(symbol), range_start: history(symbol).candles[0]?.time ?? null}, underlying: under ? {status: 'AVAILABLE', reason: '', ...history(under)} : null,
      alerts: {status: 'AVAILABLE', reason: '', items: ideas},
      journal: mine ? {status: JOURNAL.status, reason: '', items: (JOURNAL.items || []).filter((f: any) => f.symbol === symbol)} : null, oi: null}));
  });
}
