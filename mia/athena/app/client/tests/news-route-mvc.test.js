import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createNewsController } from '../lib/server/news/news-controller.js';
import { createNewsService } from '../lib/server/news/news-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'news', 'route.js'), 'utf8');

describe('news route MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('newsController.get(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|serverBackend\(/);
  });

  it('passes only the query to the service and maps its response status/body', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 200, body: { items: [], total: 0 } }) };
    const controller = createNewsController(service);
    const response = await controller.get(new Request('http://localhost/api/news?region=IN', {
      headers: { cookie: 'private=session', authorization: 'Bearer private' },
    }));
    expect(service.get).toHaveBeenCalledWith('?region=IN');
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ items: [], total: 0 });
  });

  it('keeps no-store transport, last-good stale fallback, and 503 before first success', async () => {
    const request = vi.fn()
      .mockResolvedValueOnce({ status: 200, json: async () => ({ items: [{ id: 'n1' }], total: 1 }) })
      .mockRejectedValueOnce(new Error('offline'));
    const service = createNewsService({ backendUrl: () => 'http://athena:8000', request });
    expect(await service.get('?region=IN')).toEqual({ status: 200, body: { items: [{ id: 'n1' }], total: 1 } });
    const [url, options] = request.mock.calls[0];
    expect(url).toBe('http://athena:8000/news?region=IN');
    expect(options.cache).toBe('no-store');
    expect(options.signal).toBeInstanceOf(AbortSignal);
    expect(options.headers).toBeUndefined();
    expect(await service.get()).toEqual({ status: 200, body: { items: [{ id: 'n1' }], total: 1, stale: true } });

    const unavailable = createNewsService({ request: vi.fn().mockRejectedValue(new Error('offline')) });
    expect(await unavailable.get()).toEqual({
      status: 503, body: { message: 'News service could not be reached.', detail: 'offline' },
    });
  });
});
