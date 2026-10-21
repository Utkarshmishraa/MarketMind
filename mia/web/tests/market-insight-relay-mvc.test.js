import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GET } from '../app/api/market-insight/[...path]/route.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'market-insight', '[...path]', 'route.js'), 'utf8');

describe('Market Insight relay MVC boundary', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('marketInsightRelayController.get(request, context)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|insightRelayPath/);
  });

  it('forwards allow-listed reads without browser cookies and keeps cache disabled', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ indices: [], source: 'KITE_LIVE' }) });
    vi.stubGlobal('fetch', fetchMock);
    const response = await GET(
      new Request('http://localhost/api/market-insight/market/indices?limit=3', { headers: { cookie: 'session=private' } }),
      { params: { path: ['market', 'indices'] } },
    );

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ indices: [], source: 'KITE_LIVE' });
    expect(fetchMock).toHaveBeenCalledWith('http://127.0.0.1:8004/api/market/indices?limit=3', expect.objectContaining({
      cache: 'no-store', headers: { accept: 'application/json' },
    }));
    expect(JSON.stringify(fetchMock.mock.calls[0][1].headers)).not.toContain('private');
  });

  it('rejects a non-read path before network access and redacts upstream error fields', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const refused = await GET(new Request('http://localhost/x'), { params: { path: ['tracker', 'toggle'] } });
    expect(refused.status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false, status: 503, json: async () => ({ detail: 'session unavailable', status: 'TOKEN_EXPIRED', provider: 'KITE', secret: 'never expose' }),
    }));
    const failed = await GET(new Request('http://localhost/x'), { params: { path: ['oi', 'analytics', 'NIFTY'] } });
    expect(failed.status).toBe(503);
    expect(await failed.json()).toEqual({ detail: 'session unavailable', status: 'TOKEN_EXPIRED', provider: 'KITE' });
    expect(failed.headers.get('cache-control')).toBe('no-store');
  });
});
