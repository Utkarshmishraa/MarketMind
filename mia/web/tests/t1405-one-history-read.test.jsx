// T-1405 (live 29 Oct 10:58: Charts read /mia-backend/server/zerodha/candles/history twice with the identical URL and
// query ~600 ms apart on load). Measured in a tab of its own on /chart (RELIANCE26NOV1200CE with RELIANCE above it): the
// underlying pane read RELIANCE 15minute 1D at 397 ms, the main chart's history arrived, then the pane read the SAME URL
// again at 1051 ms and only then the older page. Root cause: the paired pane's one read had `historyStart` (the main
// chart's first bar, known only after the main read) in its query key, so its arrival re-ran the range read. Now the
// range read and the older page are two reads; the range read never depends on historyStart.
// Mini DOM + React's client renderer, mocked reads, fake timers; every candle is SIMULATED.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';

const urls = vi.hoisted(() => []);
const T0 = 1_761_709_500;   // a 15-minute bar (SIMULATED day)
vi.mock('../lib/get-json.js', () => ({getJson: async (url) => {
  urls.push(url);
  const older = url.includes('before=');
  const start = older ? T0 - 26 * 900 : T0;
  return {candles: Array.from({length: older ? 25 : 8}, (_, i) => ({time: start + i * 900, open: 1, high: 2, low: 0.5, close: 1.5, volume: 10})),
    source: 'kite', is_index: false};
}}));
vi.mock('../lib/api-client.js', () => ({subscribeLivePricesStream: () => ({close() {}})}));
vi.mock('../components/market-insight/CandlesChart', () => ({default: () => null}));

let createRoot, QueryClient, QueryClientProvider, usePaneHistory;
beforeAll(async () => {
  vi.useFakeTimers({now: T0 * 1000 + 3 * 3600_000, toFake: ['Date', 'setInterval', 'clearInterval', 'setTimeout', 'clearTimeout']});
  installMiniDom();
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({QueryClient, QueryClientProvider} = await import('@tanstack/react-query'));
  ({usePaneHistory} = await import('../components/chart/PairedChart.jsx'));
});
afterAll(() => { vi.useRealTimers(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

const flush = ms => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

describe('T-1405: one candles/history read per URL on the Charts page load', () => {
  it('the main chart first bar arriving reads only the older page, never the same range again (old code: the range twice)', async () => {
    const seen = {data: null};
    function Pane({historyStart}) {
      seen.data = usePaneHistory({identity: {symbol: 'RELIANCE', exchange: null}, range: '1D', timeframe: '15minute', historyStart, enabled: true}).data;
      return null;
    }
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const root = createRoot(document.createElement('div'));
    const draw = start => act(() => root.render(<QueryClientProvider client={client}><Pane historyStart={start} /></QueryClientProvider>));
    draw(null);
    await flush(100);
    expect(urls).toHaveLength(1);                 // the range read
    expect(seen.data.candles).toHaveLength(8);
    draw(T0 - 20 * 900);                          // the main chart's history arrives: it starts 20 bars earlier
    await flush(100);
    const range = urls.filter(u => !u.includes('before='));
    expect(range).toHaveLength(1);                // old code: 2 (the identical range URL again)
    expect(new Set(urls).size).toBe(urls.length); // no URL read twice
    expect(urls.filter(u => u.includes('before='))).toHaveLength(1);
    expect(seen.data.candles).toHaveLength(33);   // the older page joined the range's candles
    draw(T0 - 20 * 900);                          // a re-render with the same start reads nothing
    await flush(100);
    expect(urls).toHaveLength(2);
    act(() => root.unmount());
    client.clear();
  });
});
