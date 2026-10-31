import { afterEach, describe, expect, it, vi } from 'vitest';

import { getMarketNews, getPortfolioInsights, triggerTickerScan, subscribeLivePricesStream, getBatchHealth } from '../lib/api-client.js';

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('api-client domain fetchers', () => {
  it('subscribes to portfolio prices through the server proxy prefix (T-1209: no Next SSE handler)', () => {
    const streams = [];
    class MockEventSource {
      constructor(url) { this.url = url; this.close = vi.fn(); streams.push(this); }
    }
    vi.stubGlobal('EventSource', MockEventSource);
    vi.stubGlobal('window', {});   // T-1209: a browser (EventSource is browser-only), so the proxy prefix applies
    const onPrice = vi.fn();
    const subscription = subscribeLivePricesStream(onPrice, ['INFY', 'TCS']);
    expect(streams[0].url).toBe('/mia-backend/server/zerodha/prices/stream?symbols=INFY,TCS');
    streams[0].onmessage({data: JSON.stringify({source: 'KITE_WEBSOCKET', prices: []})});
    streams[0].onerror();
    expect(onPrice).toHaveBeenCalledWith({source: 'KITE_WEBSOCKET', prices: []});
    expect(onPrice).toHaveBeenLastCalledWith({source: 'none', prices: [], ws: {connected: false}, error: 'ticker_stream_unavailable'});
    subscription.close();
    expect(streams[0].close).toHaveBeenCalledOnce();
  });

  it('reopens a price stream the browser closed after a 503 so the chart price does not freeze (T-786)', () => {
    vi.useFakeTimers();
    const streams = [];
    class MockEventSource {
      static CLOSED = 2;
      constructor(url) { this.url = url; this.readyState = 0; this.close = vi.fn(); streams.push(this); }
    }
    vi.stubGlobal('EventSource', MockEventSource);
    vi.stubGlobal('window', {});   // T-1209: a browser (EventSource is browser-only), so the proxy prefix applies
    const onPrice = vi.fn();
    const subscription = subscribeLivePricesStream(onPrice, ['NSE:NIFTY']);
    streams[0].readyState = MockEventSource.CLOSED;            // proxy answered 503 while the server restarted
    streams[0].onerror();
    vi.advanceTimersByTime(1000);
    expect(streams).toHaveLength(2);
    expect(streams[1].url).toBe('/mia-backend/server/zerodha/prices/stream?symbols=NSE%3ANIFTY');
    streams[1].onmessage({data: JSON.stringify({source: 'KITE_WEBSOCKET', prices: [{symbol: 'NIFTY', ltp: 22753}]})});
    expect(onPrice).toHaveBeenLastCalledWith({source: 'KITE_WEBSOCKET', prices: [{symbol: 'NIFTY', ltp: 22753}]});
    streams[1].readyState = 0;                                 // a transient drop the browser retries itself
    streams[1].onerror();
    vi.advanceTimersByTime(60_000);
    expect(streams).toHaveLength(2);
    streams[1].readyState = MockEventSource.CLOSED;
    streams[1].onerror();
    subscription.close();
    vi.advanceTimersByTime(60_000);
    expect(streams).toHaveLength(2);
    vi.useRealTimers();
  });

  it('allows a cold Windows archive health read to finish without the old 8s abort', async () => {
    vi.useFakeTimers();
    let finish;
    vi.stubGlobal('fetch', vi.fn((_url, _init) => new Promise(resolve => {
      finish = () => resolve({ok: true, headers: {get: () => 'application/json'}, json: async () => ({jobs: []})});
    })));
    const pending = getBatchHealth();
    await Promise.resolve();
    await vi.advanceTimersByTimeAsync(9000);
    expect(fetch.mock.calls[0][1].signal.aborted).toBe(false);
    finish();
    await expect(pending).resolves.toEqual({jobs: []});
    vi.useRealTimers();
  });

  it('surfaces portfolio insight errors returned by a successful proxy response', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true,
      json: async () => ({ error: 'No holdings provided' }),
    })));

    await expect(getPortfolioInsights([])).rejects.toThrow('No holdings provided');
  });

  it('calls the unfiltered market news proxy with a bounded page size', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));

    await getMarketNews({ offset: 60, limit: 100, refresh: true });

    const [url, options] = fetch.mock.calls[0];
    const params = new URLSearchParams(url.split('?')[1]);
    expect(url).toMatch(/^http:\/\/127\.0\.0\.1:8000\/news\?/);
    expect(Object.fromEntries(params)).toMatchObject({
      region: 'ALL',
      large_only: 'false',
      include_us_macro: 'true',
      min_sources: '1',
      offset: '60',
      limit: '60',
      refresh: 'true',
    });
    expect(options).toEqual(expect.objectContaining({ cache: 'no-store' }));
  });

  it('calls ticker scan trigger endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ accepted: true }) })));

    await triggerTickerScan({ forceUniverseRefresh: true });

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/tickers/scan/run', expect.objectContaining({ method: 'POST' }));
  });

  it('surfaces ticker scan trigger error message from proxy', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({ message: 'Ticker scan proxy could not reach the AI service.' }) })));

    await expect(triggerTickerScan({})).rejects.toThrow('Ticker scan proxy could not reach the AI service.');
  });

  it('throws clean error for failed response', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({}) })));

    await expect(getMarketNews()).rejects.toThrow('Failed to fetch market news');
  });
});
