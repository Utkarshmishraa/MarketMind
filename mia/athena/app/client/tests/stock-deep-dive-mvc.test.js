import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createStockDeepDiveController } from '../lib/server/stocks/deep-dive-controller.js';
import { createStockDeepDiveService } from '../lib/server/stocks/deep-dive-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'stocks', '[ticker]', 'deep-dive', 'route.js'), 'utf8');

describe('stock deep-dive MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('stockDeepDiveController.get(request, context)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|serverBackendUrl/);
  });

  it('passes the ticker and query without browser headers and preserves status/body', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 206, body: { ticker: 'NIFTY50', outlook: 'neutral' } }) };
    const controller = createStockDeepDiveController(service);
    const response = await controller.get(
      new Request('http://localhost/api/stocks/NIFTY50/deep-dive?range=1y', { headers: { cookie: 'private=session' } }),
      { params: Promise.resolve({ ticker: 'NIFTY50' }) },
    );

    expect(service.get).toHaveBeenCalledWith('NIFTY50', '?range=1y');
    expect(response.status).toBe(206);
    expect(await response.json()).toEqual({ ticker: 'NIFTY50', outlook: 'neutral' });
  });

  it('uses an encoded Athena URL, no-store fetch, and stable unavailable DTO', async () => {
    const request = vi.fn().mockResolvedValue({ status: 200, json: async () => ({ ticker: 'A B', outlook: 'bullish' }) });
    const backendUrl = vi.fn((_name, path) => `http://athena:8000${path}`);
    const service = createStockDeepDiveService({ backendUrl, request });
    expect(await service.get('A B', '?range=1y')).toEqual({ status: 200, body: { ticker: 'A B', outlook: 'bullish' } });
    expect(backendUrl).toHaveBeenCalledWith('athena', '/stocks/A%20B/deep-dive?range=1y');
    expect(request).toHaveBeenCalledWith('http://athena:8000/stocks/A%20B/deep-dive?range=1y', { cache: 'no-store' });

    const unavailable = createStockDeepDiveService({ request: vi.fn().mockRejectedValue(new Error('offline')) });
    expect(await unavailable.get('NIFTY50')).toEqual({ status: 502, body: { message: 'AI service unavailable' } });
  });
});
