import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createTickerUniverseController } from '../lib/server/tickers/universe-controller.js';
import { createTickerUniverseService } from '../lib/server/tickers/universe-service.server.js';

const source = (path) => readFileSync(join(__dirname, '..', path), 'utf8');

describe('ticker universe MVC boundary', () => {
  it('keeps the route as a thin HTTP adapter', () => {
    const route = source('app/api/tickers/universe/route.js');
    expect(route.split(/\r?\n/).length).toBeLessThanOrEqual(10);
    expect(route).toContain('tickerUniverseController.getUniverse(request)');
    expect(route).toContain('tickerUniverseController.syncUniverse(request)');
    expect(route).not.toMatch(/\bhttp\.request|lastUniverseByQuery|NextResponse\.json|serverBackendRequestOptions/);
  });

  it('preserves request, success, stale, and offline behavior through the service', async () => {
    const requestBackend = vi.fn()
      .mockResolvedValueOnce({ status: 200, data: { items: [{ symbol: 'NIFTY' }], total: 1 } })
      .mockRejectedValueOnce(new Error('offline'))
      .mockRejectedValueOnce(new Error('offline'));
    const service = createTickerUniverseService({ requestBackend, now: () => 123 });
    const request = new Request('http://localhost/api/tickers/universe?limit=1', {
      headers: { 'x-request-id': 'req-1', 'x-client-page': '/tickers' },
    });

    expect(await service.getUniverse(request)).toEqual({ status: 200, data: { items: [{ symbol: 'NIFTY' }], total: 1 } });
    expect(requestBackend).toHaveBeenNthCalledWith(1, 'GET', '/tickers/universe?limit=1', 45000, expect.objectContaining({ 'x-request-id': 'req-1', 'x-client-page': '/tickers' }));
    expect(await service.getUniverse(request)).toEqual({ status: 200, data: { items: [{ symbol: 'NIFTY' }], total: 1, stale: true } });
    expect(await service.getUniverse(new Request('http://localhost/api/tickers/universe?offset=20'))).toEqual({
      status: 200, data: { items: [], total: 0, offset: 0, limit: 0, offline: true },
    });
  });

  it('keeps POST force-refresh defaults, long timeout, and safe error response', async () => {
    const service = createTickerUniverseService({ requestBackend: vi.fn().mockRejectedValue(new Error('backend timeout')) });
    const controller = createTickerUniverseController(service);
    const response = await controller.syncUniverse(new Request('http://localhost/api/tickers/universe', {
      method: 'POST', body: JSON.stringify({ forceRefresh: false }), headers: { 'content-type': 'application/json' },
    }));

    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({
      message: 'Ticker universe sync proxy could not reach the AI service.', detail: 'backend timeout',
    });

    const requestBackend = vi.fn().mockResolvedValue({ status: 200, data: { synced: true } });
    const activeService = createTickerUniverseService({ requestBackend });
    const activeController = createTickerUniverseController(activeService);
    const syncResponse = await activeController.syncUniverse(new Request('http://localhost/api/tickers/universe', {
      method: 'POST', body: JSON.stringify({ forceRefresh: false }), headers: { 'content-type': 'application/json' },
    }));
    expect(syncResponse.status).toBe(200);
    expect(requestBackend).toHaveBeenCalledWith('POST', '/tickers/universe/sync?force_refresh=false', 180000, expect.any(Object));
  });
});
