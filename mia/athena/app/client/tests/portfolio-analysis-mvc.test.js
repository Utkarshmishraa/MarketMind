import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createPortfolioAnalysisController } from '../lib/server/portfolio-analysis/controller.js';
import { createPortfolioAnalysisService } from '../lib/server/portfolio-analysis/service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'zerodha', 'portfolio-analysis', 'route.js'), 'utf8');

describe('portfolio analysis MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('portfolioAnalysisController.get(request)');
    expect(routeSource).not.toMatch(/\bfetch\s*\(|NextResponse\.json|new Map\(/);
  });

  it('maps the request query to the service and returns its response', async () => {
    const service = { get: vi.fn().mockResolvedValue({ status: 200, body: { insights: [] } }) };
    const controller = createPortfolioAnalysisController(service);
    const response = await controller.get(new Request('http://localhost/api/zerodha/portfolio-analysis?portfolio=main', {
      headers: { cookie: 'private=session', authorization: 'Bearer private' },
    }));
    expect(service.get).toHaveBeenCalledWith('?portfolio=main', expect.any(Request));
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ insights: [] });
  });

  it('coalesces in-flight reads, caches success, and serves the last good payload after an upstream failure', async () => {
    let time = 10_000;
    let resolveFetch;
    const request = vi.fn()
      .mockImplementationOnce(() => new Promise(resolve => { resolveFetch = resolve; }))
      .mockRejectedValueOnce(new Error('offline'));
    const logger = { info: vi.fn(), warn: vi.fn() };
    const service = createPortfolioAnalysisService({ backendUrl: () => 'http://athena:8000', request, now: () => time, logger });
    const requestContext = new Request('http://localhost/api/zerodha/portfolio-analysis?portfolio=main', {
      headers: {
        'x-request-id': 'req-1', 'x-correlation-id': 'corr-2', 'x-client-action': 'GET portfolio',
        referer: 'http://localhost/portfolio', cookie: 'secret-cookie', authorization: 'Bearer secret',
      },
    });
    const first = service.get('?portfolio=main', requestContext);
    const second = service.get('?portfolio=main', requestContext);
    await Promise.resolve();
    expect(request).toHaveBeenCalledTimes(1);
    const [url, options] = request.mock.calls[0];
    expect(url).toBe('http://athena:8000/zerodha/portfolio-analysis?portfolio=main');
    expect(options.cache).toBe('no-store');
    expect(options.signal).toBeInstanceOf(AbortSignal);
    expect(options.headers).toEqual({
      'x-request-id': 'req-1', 'x-correlation-id': 'corr-2', 'x-client-page': '/portfolio', 'x-client-action': 'GET portfolio',
    });
    resolveFetch({ ok: true, status: 200, json: async () => ({ insights: [{ symbol: 'RELIANCE' }] }) });
    expect(await first).toEqual({ status: 200, body: { insights: [{ symbol: 'RELIANCE' }] } });
    expect(await second).toEqual({ status: 200, body: { insights: [{ symbol: 'RELIANCE' }] } });

    expect(await service.get('?portfolio=main', requestContext)).toEqual({ status: 200, body: { insights: [{ symbol: 'RELIANCE' }] } });
    expect(request).toHaveBeenCalledTimes(1);
    time += 9000;
    expect(await service.get('?portfolio=main', requestContext)).toEqual({ status: 200, body: { insights: [{ symbol: 'RELIANCE' }] } });
    expect(request).toHaveBeenCalledTimes(2);
  });

  it('returns the explicit fallback before a successful read exists', async () => {
    const service = createPortfolioAnalysisService({ request: vi.fn().mockRejectedValue(new Error('offline')), now: () => 0, logger: { warn: vi.fn() } });
    expect(await service.get()).toMatchObject({
      status: 200,
      body: { concentrationRisk: 'unknown', sectorExposure: [], pnlCommentary: 'Live portfolio analysis is temporarily unavailable. Showing fallback state.' },
    });
    expect(service).toBeTruthy();
  });
});
