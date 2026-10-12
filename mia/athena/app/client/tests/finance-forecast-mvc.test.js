import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createFinanceForecastController } from '../lib/server/finance/forecast-controller.js';
import { createFinanceForecastService } from '../lib/server/finance/forecast-service.server.js';
import { financeForecastResponseDto } from '../lib/server/finance/forecast-dto.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'finance', 'forecast', 'route.js'), 'utf8');
const successPayload = {
  currency: 'INR',
  accounts: [{ accountId: 'acct-1', points: [{ date: '2026-10-12', projectedBalance: 1250.5, internalId: 'hidden' }] }],
  explanationCard: {
    id: 'forecast-1', moduleTag: 'finance', title: 'Forecast', summary: 'Trend', summaryParts: ['Based on transactions'],
    confidence: 0.84, sourceCount: 1, timestamp: '2026-10-12T09:00:00Z',
    detail: { accountId: 'acct-1', allocationSummary: 'Projected trend', forecastWindowDays: 14, forecastDelta: 25.5, internalPath: '/secret' },
    apiKey: 'must not escape',
  },
  internalPath: '/secret',
};

describe('finance forecast MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('financeForecastController.get()');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|serverBackend\(|FALLBACK/);
  });

  it('maps the controller response without changing the endpoint status or body', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 502, body: { detail: 'upstream unavailable' } }) };
    const response = await createFinanceForecastController(service).get();
    expect(service.get).toHaveBeenCalledOnce();
    expect(response.status).toBe(502);
    expect(await response.json()).toEqual({ detail: 'upstream unavailable' });
  });

  it('requests Athena with no-store and the established ten-second timeout', async () => {
    const request = vi.fn().mockResolvedValue({ status: 200, json: async () => successPayload });
    const service = createFinanceForecastService({ backendUrl: () => 'http://athena:8000', request });
    expect(await service.get()).toEqual({ status: 200, body: financeForecastResponseDto(successPayload) });
    expect(request).toHaveBeenCalledOnce();
    const [url, options] = request.mock.calls[0];
    expect(url).toBe('http://athena:8000/finance/forecast');
    expect(options.cache).toBe('no-store');
    expect(options.signal).toBeInstanceOf(AbortSignal);
    expect(options.signal.aborted).toBe(false);
    expect(options.headers).toBeUndefined();
  });

  it('allowlists the successful contract and drops unrecognized provider fields', () => {
    const result = financeForecastResponseDto(successPayload);
    expect(result).toEqual({
      currency: 'INR',
      accounts: [{ accountId: 'acct-1', points: [{ date: '2026-10-12', projectedBalance: 1250.5 }] }],
      explanationCard: {
        id: 'forecast-1', moduleTag: 'finance', title: 'Forecast', summary: 'Trend', summaryParts: ['Based on transactions'],
        confidence: 0.84, sourceCount: 1, timestamp: '2026-10-12T09:00:00Z',
        detail: { accountId: 'acct-1', allocationSummary: 'Projected trend', forecastWindowDays: 14, forecastDelta: 25.5 },
      },
    });
    expect(JSON.stringify(result)).not.toContain('secret');
  });

  it('preserves upstream error details and the established offline fallback', async () => {
    const upstreamError = createFinanceForecastService({
      request: vi.fn().mockResolvedValue({ status: 503, json: async () => ({ detail: 'Kite not connected', internalPath: '/secret' }) }),
    });
    expect(await upstreamError.get()).toEqual({ status: 503, body: { detail: 'Kite not connected' } });

    const offline = createFinanceForecastService({ request: vi.fn().mockRejectedValue(new Error('timeout')) });
    expect(await offline.get()).toEqual({ status: 200, body: {
      accounts: [], totalBalance: 0, forecastWindowDays: 30, forecastedBalance: 0, projectedSavings: 0, explanationCard: null, offline: true,
    } });
  });

  it('falls back to the same offline DTO when the upstream body cannot be decoded', async () => {
    const service = createFinanceForecastService({
      request: vi.fn().mockResolvedValue({ status: 200, json: async () => { throw new Error('invalid json'); } }),
    });
    expect((await service.get()).body).toMatchObject({ offline: true, accounts: [], explanationCard: null });
  });
});
