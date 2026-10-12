import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createCandleReportController } from '../lib/server/portfolio/candle-report-controller.js';
import { candleReportFallbackDto, candleReportResponseDto } from '../lib/server/portfolio/candle-report-dto.js';
import { createCandleReportService } from '../lib/server/portfolio/candle-report-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'zerodha', 'candles', 'report', 'route.js'), 'utf8');
const payload = {
  generatedAt: '2026-10-12T10:00:00Z', totalSymbols: 1, totalSizeBytes: 4096, noDataSymbols: 2, sampleSize: 1,
  symbols: [{ symbol: 'RELIANCE', bars: 500, firstDate: '2024-10-01', lastDate: '2026-10-10', staleDays: 1, internalPath: '/private' }],
  serverPath: '/private', apiKey: 'hidden',
};
const logger = { info: vi.fn(), warn: vi.fn() };
const upstream = (data, ok = true, status = 200) => ({ ok, status, json: async () => data });

describe('candle storage report MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('candleReportController.get(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|CACHE_TTL_MS|cachedPayload/);
  });

  it('allowlists the public report and symbol summary fields', () => {
    const result = candleReportResponseDto(payload);
    expect(result).toEqual({
      generatedAt: '2026-10-12T10:00:00Z', totalSymbols: 1, totalSizeBytes: 4096, noDataSymbols: 2, sampleSize: 1,
      symbols: [{ symbol: 'RELIANCE', bars: 500, firstDate: '2024-10-01', lastDate: '2026-10-10', staleDays: 1 }],
    });
    expect(JSON.stringify(result)).not.toContain('private');
    expect(() => candleReportResponseDto({ symbols: 'invalid' })).toThrow('Invalid candle report');
    expect(candleReportFallbackDto()).toEqual({ symbols: [], totalSymbols: 0, totalSizeBytes: 0, offline: true });
  });

  it('maps the controller request and response without changing the fallback status', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 200, body: candleReportFallbackDto() }) };
    const controller = createCandleReportController(service);
    const response = await controller.get(new Request('http://localhost/api/zerodha/candles/report', { headers: { 'x-request-id': 'req-1' } }));
    expect(service.get).toHaveBeenCalledWith(expect.objectContaining({ requestId: 'req-1' }));
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(candleReportFallbackDto());
  });

  it('uses a no-store GET, forwards trace metadata and applies the cold timeout', async () => {
    const request = vi.fn().mockResolvedValue(upstream(payload));
    const timeout = vi.fn(milliseconds => AbortSignal.timeout(milliseconds));
    const service = createCandleReportService({ backendUrl: () => 'http://athena:8000', request, timeout, logger });
    const input = { headers: new Headers({ 'x-request-id': 'req-2' }), requestId: 'req-2' };
    expect(await service.get(input)).toEqual({ status: 200, body: candleReportResponseDto(payload) });
    expect(request.mock.calls[0][0]).toBe('http://athena:8000/zerodha/candles/report');
    expect(request.mock.calls[0][1]).toMatchObject({ cache: 'no-store', headers: input.headers });
    expect(request.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
    expect(timeout).toHaveBeenCalledWith(12000);
  });

  it('serves a fresh 20-second cache and keeps the last good value with the warm timeout', async () => {
    let now = 1000;
    const request = vi.fn().mockResolvedValueOnce(upstream(payload)).mockRejectedValueOnce(new Error('transport detail'));
    const timeout = vi.fn(milliseconds => AbortSignal.timeout(milliseconds));
    const service = createCandleReportService({ request, timeout, now: () => now, logger });
    const input = { headers: new Headers(), requestId: '-' };
    const first = await service.get(input);
    now += 10000;
    expect(await service.get(input)).toEqual(first);
    expect(request).toHaveBeenCalledOnce();
    now += 11000;
    expect(await service.get(input)).toEqual(first);
    expect(request).toHaveBeenCalledTimes(2);
    expect(timeout).toHaveBeenNthCalledWith(1, 12000);
    expect(timeout).toHaveBeenNthCalledWith(2, 5000);
  });

  it('returns the offline fallback for upstream status errors and malformed JSON', async () => {
    const failed = createCandleReportService({ request: vi.fn().mockResolvedValue(upstream({ detail: 'private' }, false, 503)), logger });
    expect(await failed.get({ headers: new Headers() })).toEqual({ status: 200, body: candleReportFallbackDto() });
    const malformed = createCandleReportService({ request: vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => { throw new SyntaxError('bad JSON'); } }), logger });
    expect(await malformed.get({ headers: new Headers() })).toEqual({ status: 200, body: candleReportFallbackDto() });
  });
});
