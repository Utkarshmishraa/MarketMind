import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createTickerAnalysisController } from '../lib/server/tickers/analysis-controller.js';
import { createTickerAnalysisService } from '../lib/server/tickers/analysis-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'tickers', '[symbol]', 'analysis', 'route.js'), 'utf8');

describe('ticker analysis MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('tickerAnalysisController.get(request, context)');
    expect(routeSource).not.toMatch(/\bhttp\.request|NextResponse\.json|serverBackendRequestOptions/);
  });

  it('passes only symbol and query to the server service and preserves backend status/body', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 404, body: { detail: 'missing data' } }) };
    const controller = createTickerAnalysisController(service);
    const response = await controller.get(
      new Request('http://localhost/api/tickers/RELIANCE/analysis?exchange=NSE', { headers: { cookie: 'private=session' } }),
      { params: Promise.resolve({ symbol: 'RELIANCE' }) },
    );

    expect(service.get).toHaveBeenCalledWith('RELIANCE', '?exchange=NSE');
    expect(response.status).toBe(404);
    expect(await response.json()).toEqual({ detail: 'missing data' });
  });

  it('preserves encoded backend paths and converts service failures to the established 503 DTO', async () => {
    const requestBackend = vi.fn().mockResolvedValue({ status: 200, body: { symbol: 'A B', score: 72 } });
    const service = createTickerAnalysisService({ requestBackend });
    expect(await service.get('A B', '?force=true')).toEqual({ status: 200, body: { symbol: 'A B', score: 72 } });
    expect(requestBackend).toHaveBeenCalledWith('/tickers/A%20B/analysis?force=true', 45000);

    const unavailable = createTickerAnalysisService({ requestBackend: vi.fn().mockRejectedValue(new Error('backend timeout')) });
    expect(await unavailable.get('NIFTY')).toEqual({
      status: 503,
      body: { message: 'Ticker analysis proxy could not reach the AI service.', detail: 'backend timeout' },
    });
  });
});
