import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  createFinanceAccount,
  getConsolidatedNews,
  getAuditView,
  getDetail,
  getFinanceAccounts,
  getFinanceForecast,
  getFinanceTransactions,
  getGpuStats,
  getLedgerMaintenance,
  getLlmStatus,
  getMetrics,
  getMarketNews,
  getNews,
  getOrdersView,
  getPortfolioView,
  getPortfolioInsights,
  getStockDeepDive,
  getZerodhaHoldings,
  getZerodhaPortfolioAnalysis,
  syncTickerUniverse,
  triggerTickerScan,
  runSalaryCredit,
  getSettingsView,
  getBacktestRuns,
  runBacktest,
  subscribeScanStatusSocket,
} from '../lib/api-client.js';

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('api-client domain fetchers', () => {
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

    await getDetail('raw-abc', 'athena-local-lite');

    expect(fetch).toHaveBeenCalledWith(
      'http://127.0.0.1:8000/news/raw-abc?ai_model=athena-local-lite',
      expect.objectContaining({ cache: 'no-store' })
    );
  });

  it('calls metrics endpoint directly on AI service', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));

    await getMetrics();

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/ai/metrics', expect.any(Object));
  });

  it('calls dedicated AI diagnostics endpoints without caching', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ available: true }) })));

    await getLlmStatus();
    await getGpuStats();

    expect(fetch).toHaveBeenNthCalledWith(1, 'http://127.0.0.1:8000/ai/llm-status', expect.objectContaining({ cache: 'no-store' }));
    expect(fetch).toHaveBeenNthCalledWith(2, 'http://127.0.0.1:8000/ai/gpu-stats', expect.objectContaining({ cache: 'no-store' }));
  });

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

    await getStockDeepDive('NIFTY50', 'athena-local-lite');

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/stocks/NIFTY50/deep-dive?ai_model=athena-local-lite', expect.any(Object));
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

    await getZerodhaPortfolioAnalysis('athena-local-lite');

    expect(fetch).toHaveBeenCalledWith('http://127.0.0.1:8000/zerodha/portfolio-analysis?ai_model=athena-local-lite&portfolio=utkarsh', expect.any(Object));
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
