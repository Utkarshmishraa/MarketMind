import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createHoldingsController } from '../lib/server/portfolio/holdings-controller.js';
import { holdingsRequestDto, holdingsResponseDto } from '../lib/server/portfolio/holdings-dto.js';
import { createHoldingsService } from '../lib/server/portfolio/holdings-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'zerodha', 'holdings', 'route.js'), 'utf8');
const holding = { symbol: 'RELIANCE', quantity: 2, avgPrice: 1200, ltp: 1250, pnl: 100, dayChangePct: 1.2, sector: 'Energy', exchange: 'NSE', instrumentToken: 123, isin: 'INE002A01018', companyName: 'Reliance Industries', api_secret: 'hidden' };
const logger = { info: vi.fn(), warn: vi.fn() };
const response = (payload, { status = 200, source = 'kite', syncedAt = '2026-10-12T09:00:00Z' } = {}) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => payload,
  headers: new Headers({ 'X-Holdings-Source': source, 'X-Holdings-Synced-At': syncedAt }),
});

describe('Zerodha holdings MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('holdingsController.get(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|CACHE_TTL_MS|inflight|cache\.set/);
  });

  it('maps only the published HoldingDTO fields', () => {
    expect(holdingsResponseDto([holding])).toEqual([{
      symbol: 'RELIANCE', quantity: 2, avgPrice: 1200, ltp: 1250, pnl: 100, dayChangePct: 1.2,
      sector: 'Energy', exchange: 'NSE', instrumentToken: 123, isin: 'INE002A01018', companyName: 'Reliance Industries',
    }]);
    expect(() => holdingsResponseDto({ detail: 'bad' })).toThrow('Invalid holdings response');
  });

  it('keeps safe request and trace metadata while encoding the portfolio query', () => {
    const dto = holdingsRequestDto(new Request('http://localhost/api/zerodha/holdings?portfolio=core%20%26%20infra', {
      headers: { 'x-request-id': 'req-1', 'x-correlation-id': 'corr-1', referer: 'http://localhost/portfolio?tab=1', cookie: 'private' },
    }));
    expect(dto.portfolio).toBe('core & infra');
    expect(dto.path).toBe('/zerodha/holdings?portfolio=core%20%26%20infra');
    expect([...dto.headers.entries()]).toEqual([
      ['x-client-action', 'GET /api/zerodha/holdings?portfolio=core%20%26%20infra'],
      ['x-client-page', '/portfolio'], ['x-correlation-id', 'corr-1'], ['x-request-id', 'req-1'],
    ]);
    expect(dto.requestId).toBe('req-1');
  });

  it('maps result status and source metadata through the controller', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 503, body: { detail: 'Kite token expired' }, source: 'unavailable', syncedAt: '' }) };
    const controller = createHoldingsController(service);
    const result = await controller.get(new Request('http://localhost/api/zerodha/holdings'));
    expect(service.get).toHaveBeenCalledWith(expect.objectContaining({ portfolio: 'utkarsh' }));
    expect(result.status).toBe(503);
    expect(result.headers.get('X-Holdings-Source')).toBe('unavailable');
    expect(await result.json()).toEqual({ detail: 'Kite token expired' });
  });

  it('sends a no-store Athena GET with forwarded trace headers and a bounded timeout', async () => {
    const request = vi.fn().mockResolvedValue(response([holding]));
    const timeout = vi.fn((seconds) => AbortSignal.timeout(seconds));
    const service = createHoldingsService({ backendUrl: () => 'http://athena:8000', request, timeout, logger });
    const dto = holdingsRequestDto(new Request('http://localhost/api/zerodha/holdings?portfolio=main', { headers: { 'x-request-id': 'req-2' } }));
    expect(await service.get(dto)).toMatchObject({ status: 200, body: [{ symbol: 'RELIANCE' }], source: 'kite' });
    expect(request.mock.calls[0][0]).toBe('http://athena:8000/zerodha/holdings?portfolio=main');
    expect(request.mock.calls[0][1]).toMatchObject({ cache: 'no-store', headers: dto.headers });
    expect(request.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
    expect(timeout).toHaveBeenCalledWith(12000);
  });

  it('serves an eight-second cache hit and coalesces concurrent misses', async () => {
    let now = 1000;
    const request = vi.fn().mockResolvedValue(response([holding]));
    const service = createHoldingsService({ backendUrl: () => 'http://athena:8000', request, now: () => now, logger });
    const args = holdingsRequestDto(new Request('http://localhost/api/zerodha/holdings'));
    await service.get(args);
    await service.get(args);
    expect(request).toHaveBeenCalledOnce();

    now += 8001;
    let resolveRequest;
    request.mockReturnValueOnce(new Promise((resolve) => { resolveRequest = resolve; }));
    const first = service.get(args);
    const second = service.get(args);
    resolveRequest(response([holding]));
    await Promise.all([first, second]);
    expect(request).toHaveBeenCalledTimes(2);
  });

  it('uses stale successful data after a later upstream error', async () => {
    let now = 1000;
    const request = vi.fn().mockResolvedValueOnce(response([holding])).mockResolvedValueOnce(response({ detail: 'upstream failed' }, { status: 503 }));
    const service = createHoldingsService({ backendUrl: () => 'http://athena:8000', request, now: () => now, logger });
    const args = holdingsRequestDto(new Request('http://localhost/api/zerodha/holdings'));
    await service.get(args);
    now += 9000;
    expect(await service.get(args)).toMatchObject({ status: 200, body: [{ symbol: 'RELIANCE' }], source: 'kite' });
  });

  it('returns explicit unavailable responses for malformed JSON and network failures', async () => {
    const malformed = createHoldingsService({ request: vi.fn().mockResolvedValue({ ...response([]), json: async () => { throw new SyntaxError('bad payload'); } }), logger });
    expect(await malformed.get(holdingsRequestDto(new Request('http://localhost/api/zerodha/holdings'))))
      .toMatchObject({ status: 502, body: { detail: 'MarketMind server returned invalid holdings data' }, source: 'unavailable' });
    const offline = createHoldingsService({ request: vi.fn().mockRejectedValue(new Error('private transport detail')), logger });
    expect(await offline.get(holdingsRequestDto(new Request('http://localhost/api/zerodha/holdings'))))
      .toMatchObject({ status: 503, body: { detail: 'MarketMind server unreachable from the web app' }, source: 'unavailable' });
  });
});
