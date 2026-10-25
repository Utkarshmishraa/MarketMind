import { afterEach, describe, expect, it, vi } from 'vitest';

import { createFinanceAccount, getConsolidatedNews, getAuditView, getDetail, getFinanceAccounts, getFinanceForecast, getFinanceTransactions, getLedgerMaintenance, getMarketNews, getNews, getOrdersView, getPortfolioView, getPortfolioInsights, getStockDeepDive, getZerodhaHoldings, getZerodhaPortfolioAnalysis, syncTickerUniverse, triggerTickerScan, runSalaryCredit, getSettingsView, getBacktestRuns, runBacktest, subscribeScanStatusSocket, subscribeLivePricesStream, getBatchHealth } from '../lib/api-client.js';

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

  it('calls news endpoint directly on AI service', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));

    await getNews('region=IN&limit=1');

    expect(fetch).toHaveBeenCalledWith(
      'http://127.0.0.1:8000/news?region=IN&limit=1',
      expect.objectContaining({ cache: 'no-store' })
    );
  });

  it('calls detail endpoint directly on AI service', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));

    await getDetail('raw-abc');

    expect(fetch).toHaveBeenCalledWith(
      'http://127.0.0.1:8000/news/raw-abc',
      expect.objectContaining({ cache: 'no-store' })
    );
  });

  // T-196: getMetrics / getLlmStatus / getGpuStats moved to AIAD with the AI views (T-104); their tests went with them.

  it('waits for a connecting scan socket to open before closing it', () => {
    const sockets = [];
    class MockWebSocket {
      constructor() {
        this.readyState = 0;
        this.close = vi.fn();
        sockets.push(this);
      }
    }
    vi.stubGlobal('WebSocket', MockWebSocket);
    const statuses = [];

    const subscription = subscribeScanStatusSocket(vi.fn(), (status) => statuses.push(status));
    subscription.close();

    expect(sockets[0].close).not.toHaveBeenCalled();
    sockets[0].readyState = 1;
    sockets[0].onopen();
    expect(sockets[0].close).toHaveBeenCalledOnce();
    expect(statuses).toEqual(['closed']);
  });

  it('calls ledger maintenance endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ ok: true }) })));

    const payload = await getLedgerMaintenance();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/ledger-maintenance', expect.any(Object));
    expect(payload).toEqual({ ok: true });
  });

  it('calls orders endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));

    await getOrdersView();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/orders', expect.any(Object));
  });

  it('calls portfolio endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));

    await getPortfolioView();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/portfolio', expect.any(Object));
  });

  it('surfaces portfolio insight errors returned by a successful proxy response', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true,
      json: async () => ({ error: 'No holdings provided' }),
    })));

    await expect(getPortfolioInsights([])).rejects.toThrow('No holdings provided');
  });

  it('calls audit endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));

    await getAuditView();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/audit', expect.any(Object));
  });

  it('calls settings endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));

    await getSettingsView();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/settings', expect.any(Object));
  });

  it('calls finance accounts endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));

    await getFinanceAccounts();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/finance/accounts', expect.any(Object));
  });

  it('calls create finance account endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ id: 'acc-1' }) })));

    await createFinanceAccount({ name: 'x', bankName: 'y', openingBalance: 0, currency: 'INR' });

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/finance/accounts', expect.objectContaining({ method: 'POST' }));
  });

  it('calls finance transactions endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));

    await getFinanceTransactions('acc-1');

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/finance/transactions?account_id=acc-1', expect.any(Object));
  });

  it('calls salary credit endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ buckets: [] }) })));

    await runSalaryCredit({ accountId: 'acc-1', amount: 50000, postedAt: '2026-07-01T00:00:00+00:00' });

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/finance/salary-credit', expect.objectContaining({ method: 'POST' }));
  });

  it('calls finance forecast endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ accounts: [] }) })));

    await getFinanceForecast();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/finance/forecast', expect.any(Object));
  });

  it('calls consolidated news proxy endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ([]) })));

    await getConsolidatedNews('region=IN&min_sources=2');

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/news/consolidated?region=IN&min_sources=2', expect.any(Object));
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

  it('calls stock deep-dive proxy endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ ticker: 'NIFTY50' }) })));

    await getStockDeepDive('NIFTY50');

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/stocks/NIFTY50/deep-dive', expect.any(Object));
  });

  it('calls zerodha holdings endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok: true,
      headers: { get: () => null },
      json: async () => ([]),
    })));

    await getZerodhaHoldings();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/zerodha/holdings?portfolio=utkarsh', expect.objectContaining({ cache: 'no-store' }));
  });

  it('calls zerodha portfolio analysis endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));

    await getZerodhaPortfolioAnalysis();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/zerodha/portfolio-analysis?portfolio=utkarsh', expect.any(Object));
  });

  it('calls ticker scan trigger endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ accepted: true }) })));

    await triggerTickerScan({ forceUniverseRefresh: true });

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/tickers/scan/run', expect.objectContaining({ method: 'POST' }));
  });

  it('calls ticker universe sync endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ active: 1, source: 'cache' }) })));

    await syncTickerUniverse(true);

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/tickers/universe', expect.objectContaining({ method: 'POST' }));
  });

  it('calls backtest runs endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));

    await getBacktestRuns({ symbol: 'RELIANCE', limit: 5 });

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/wealth/backtest/runs?symbol=RELIANCE&limit=5', expect.objectContaining({ cache: 'no-store' }));
  });

  it('calls backtest run endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ ok: true }) })));

    await runBacktest({ symbol: 'RELIANCE', strategy: 'default' });

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/wealth/backtest/run', expect.objectContaining({ method: 'POST' }));
  });

  it('surfaces ticker scan trigger error message from proxy', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({ message: 'Ticker scan proxy could not reach the AI service.' }) })));

    await expect(triggerTickerScan({})).rejects.toThrow('Ticker scan proxy could not reach the AI service.');
  });

  it('throws clean error for failed response', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({}) })));

    await expect(getOrdersView()).rejects.toThrow('Failed to fetch orders data');
  });
});
