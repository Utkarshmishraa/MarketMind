import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createOfflineDataController } from '../lib/server/portfolio/offline-data-controller.js';
import { offlineDataFallbackDto, offlineDataResponseDto } from '../lib/server/portfolio/offline-data-dto.js';
import { createOfflineDataService } from '../lib/server/portfolio/offline-data-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'zerodha', 'offline-data', 'status', 'route.js'), 'utf8');
const payload = {
  generatedAt: '2026-10-12T10:00:00Z', totalSymbols: 1, isins: 500, instruments: { NSE: 100, BSE: 50, NSEfresh: true, BSEfresh: false, hidden: 'private' },
  symbols: [{ symbol: 'RELIANCE', bars: 500, firstDate: '2024-10-01', lastDate: '2026-10-10', updatedAt: '2026-10-11T12:00:00Z', internalPath: '/private' }], apiKey: 'hidden',
};
const logger = { info: vi.fn(), warn: vi.fn() };
const upstream = (data, ok = true, status = 200) => ({ ok, status, json: async () => data });

describe('offline-data status MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('offlineDataController.get(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|CACHE_TTL_MS|cachedPayload/);
  });

  it('allowlists offline data status, instrument freshness and coverage records', () => {
    const result = offlineDataResponseDto(payload);
    expect(result).toEqual({
      generatedAt: '2026-10-12T10:00:00Z', totalSymbols: 1, isins: 500,
      instruments: { NSE: 100, BSE: 50, NSEfresh: true, BSEfresh: false },
      symbols: [{ symbol: 'RELIANCE', bars: 500, firstDate: '2024-10-01', lastDate: '2026-10-10', updatedAt: '2026-10-11T12:00:00Z' }],
    });
    expect(JSON.stringify(result)).not.toContain('private');
    expect(() => offlineDataResponseDto({ symbols: {} })).toThrow('Invalid offline data status');
    expect(offlineDataFallbackDto()).toMatchObject({ offline: true, totalSymbols: 0, instruments: { NSEfresh: false, BSEfresh: false } });
  });

  it('maps the controller request and response', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 200, body: offlineDataFallbackDto() }) };
    const controller = createOfflineDataController(service);
    const result = await controller.get(new Request('http://localhost/api/zerodha/offline-data/status', { headers: { 'x-request-id': 'req-1' } }));
    expect(service.get).toHaveBeenCalledWith(expect.objectContaining({ requestId: 'req-1' }));
    expect(result.status).toBe(200);
    expect(await result.json()).toEqual(offlineDataFallbackDto());
  });

  it('uses no-store, safe trace headers and the eight-second timeout', async () => {
    const request = vi.fn().mockResolvedValue(upstream(payload));
    const timeout = vi.fn(milliseconds => AbortSignal.timeout(milliseconds));
    const service = createOfflineDataService({ backendUrl: () => 'http://athena:8000', request, timeout, logger });
    const headers = new Headers({ 'x-request-id': 'req-2', cookie: 'private' });
    const result = await service.get({ headers, requestId: 'req-2' });
    expect(result.body.instruments.NSE).toBe(100);
    expect(request.mock.calls[0][0]).toBe('http://athena:8000/zerodha/offline-data/status');
    expect(request.mock.calls[0][1]).toMatchObject({ cache: 'no-store', headers });
    expect(request.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
    expect(timeout).toHaveBeenCalledWith(8000);
  });

  it('serves fresh cached status for 20 seconds and falls back to last-good status on errors', async () => {
    let now = 1000;
    const request = vi.fn().mockResolvedValueOnce(upstream(payload)).mockResolvedValueOnce(upstream({}, false, 503));
    const service = createOfflineDataService({ request, now: () => now, logger });
    const input = { headers: new Headers() };
    const first = await service.get(input);
    now += 10000;
    expect(await service.get(input)).toEqual(first);
    expect(request).toHaveBeenCalledOnce();
    now += 11000;
    expect(await service.get(input)).toEqual(first);
    expect(request).toHaveBeenCalledTimes(2);
  });

  it('returns the explicit offline fallback for malformed or unreachable upstream data', async () => {
    const malformed = createOfflineDataService({ request: vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => { throw new SyntaxError('bad json'); } }), logger });
    expect(await malformed.get({ headers: new Headers() })).toEqual({ status: 200, body: offlineDataFallbackDto() });
    const offline = createOfflineDataService({ request: vi.fn().mockRejectedValue(new Error('private network error')), logger });
    expect(await offline.get({ headers: new Headers() })).toEqual({ status: 200, body: offlineDataFallbackDto() });
  });
});
