import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createConsolidatedNewsController } from '../lib/server/news/consolidated-controller.js';
import { createConsolidatedNewsService } from '../lib/server/news/consolidated-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'news', 'consolidated', 'route.js'), 'utf8');

describe('consolidated news MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('consolidatedNewsController.get(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|serverBackend\(/);
  });

  it('forwards only the query to the server service and preserves response status/body', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 206, body: [{ id: 'news-1' }] }) };
    const controller = createConsolidatedNewsController(service);
    const response = await controller.get(new Request('http://localhost/api/news/consolidated?region=IN', {
      headers: { cookie: 'private=session', authorization: 'Bearer private' },
    }));

    expect(service.get).toHaveBeenCalledWith('?region=IN');
    expect(response.status).toBe(206);
    expect(await response.json()).toEqual([{ id: 'news-1' }]);
  });

  it('uses the no-store 15-second upstream contract and keeps the empty-list fallback', async () => {
    const request = vi.fn().mockResolvedValue({ status: 200, json: async () => [{ id: 'news-1' }] });
    const service = createConsolidatedNewsService({ backendUrl: () => 'http://athena:8000', request });
    expect(await service.get('?region=IN&min_sources=2')).toEqual({ status: 200, body: [{ id: 'news-1' }] });
    const [url, options] = request.mock.calls[0];
    expect(url).toBe('http://athena:8000/news/consolidated?region=IN&min_sources=2');
    expect(options.cache).toBe('no-store');
    expect(options.signal).toBeInstanceOf(AbortSignal);
    expect(options.headers).toBeUndefined();

    const unavailable = createConsolidatedNewsService({ request: vi.fn().mockRejectedValue(new Error('offline')) });
    expect(await unavailable.get()).toEqual({ status: 200, body: [] });
  });
});
