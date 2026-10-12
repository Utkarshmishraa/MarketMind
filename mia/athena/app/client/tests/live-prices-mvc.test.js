import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createLivePricesController, livePricesController } from '../lib/server/live-prices/live-prices-controller.js';
import { livePricesResponseDto } from '../lib/server/live-prices/live-prices-dto.js';
import { createLivePricesService } from '../lib/server/live-prices/live-prices-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'zerodha', 'live-prices', 'route.js'), 'utf8');
const fixture = {
  source: 'kite_api', dataMode: 'live', marketOpen: true, fetchedAt: '2026-10-12T10:00:00Z',
  prices: [{
    symbol: 'NIFTY', exchange: 'NSE', ltp: 25001.5, snapshotLtp: 24990, ltpDiffPct: 0.05,
    open: 24980, high: 25010, low: 24970, close: 24980, volume: 5000, ohlcFresh: true,
    isSnapshot: false, isHistorical: false, netChange: 21.5, changePercent: 0.09, apiKey: 'private',
  }],
  errors: [], apiSecret: 'private',
};
const upstream = (body, ok = true, status = 200) => ({ ok, status, json: async () => body });

describe('live prices MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('livePricesController.get(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|AbortSignal\.timeout/);
  });

  it('preserves the consumed price contract and drops unrecognized provider fields', () => {
    const result = livePricesResponseDto(fixture);
    expect(result).toEqual({
      source: 'kite_api', dataMode: 'live', marketOpen: true, fetchedAt: '2026-10-12T10:00:00Z',
      prices: [{
        symbol: 'NIFTY', exchange: 'NSE', ltp: 25001.5, snapshotLtp: 24990, ltpDiffPct: 0.05,
        open: 24980, high: 25010, low: 24970, close: 24980, volume: 5000, ohlcFresh: true,
        isSnapshot: false, isHistorical: false, netChange: 21.5, changePercent: 0.09,
      }], errors: [],
    });
    expect(JSON.stringify(result)).not.toContain('private');
    expect(livePricesResponseDto({ error: 'token=hidden; /srv/mia/private.env' }))
      .toEqual({ error: 'Live prices are temporarily unavailable.' });
    expect(() => livePricesResponseDto({ prices: {} })).toThrow('Invalid live prices response');
  });

  it('maps the HTTP request and preserves upstream status', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 200, body: { source: 'none', prices: [], errors: [] } }) };
    const controller = createLivePricesController(service);
    const request = new Request('http://localhost/api/zerodha/live-prices?symbols=NIFTY');
    const response = await controller.get(request);
    expect(service.get).toHaveBeenCalledWith(request);
    expect(response.status).toBe(200);
    expect(response.headers.get('cache-control')).toBe('no-store');
    expect(await response.json()).toEqual({ source: 'none', prices: [], errors: [] });
  });

  it('uses a no-store upstream GET, encodes symbols and applies the 20-second timeout', async () => {
    const request = vi.fn().mockResolvedValue(upstream(fixture));
    const timeout = vi.fn(milliseconds => AbortSignal.timeout(milliseconds));
    const service = createLivePricesService({ backendUrl: () => 'http://athena:8000', request, timeout });
    const input = new Request('http://localhost/api/zerodha/live-prices?symbols=NIFTY%2CNSE%3ASBIN');
    const result = await service.get(input);
    expect(request.mock.calls[0][0]).toBe('http://athena:8000/zerodha/live-prices?symbols=NIFTY%2CNSE%3ASBIN');
    expect(request.mock.calls[0][1].method).toBe('GET');
    expect(request.mock.calls[0][1].cache).toBe('no-store');
    expect(request.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
    expect(timeout).toHaveBeenCalledWith(20000);
    expect(result).toMatchObject({ status: 200, body: { source: 'kite_api' } });
  });

  it('keeps safe error DTOs and returns generic offline data for malformed or unreachable upstreams', async () => {
    const denied = createLivePricesService({ request: vi.fn().mockResolvedValue(upstream({ error: 'rate limited' }, false, 429)) });
    expect(await denied.get(new Request('http://localhost/api/zerodha/live-prices')))
      .toEqual({ status: 429, body: { error: 'Live prices are temporarily unavailable.' } });

    const malformed = createLivePricesService({ request: vi.fn().mockResolvedValue(upstream({ prices: {} })) });
    expect(await malformed.get(new Request('http://localhost/api/zerodha/live-prices')))
      .toEqual({ status: 503, body: { source: 'none', prices: [], errors: ['live_prices_unavailable'] } });

    const offline = createLivePricesService({ request: vi.fn().mockRejectedValue(new Error('private path and token')) });
    const result = await offline.get(new Request('http://localhost/api/zerodha/live-prices'));
    expect(result).toEqual({ status: 503, body: { source: 'none', prices: [], errors: ['live_prices_unavailable'] } });
    expect(JSON.stringify(result)).not.toMatch(/private|token/);
  });
});
