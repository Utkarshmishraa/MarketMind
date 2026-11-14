import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { brokerController } from '../lib/server/broker/broker-controller.js';
import { brokerService, createBrokerService } from '../lib/server/broker/broker-service.server.js';
import { kiteCredentialsDto } from '../lib/server/broker/broker-dto.js';

const ROOT = join(__dirname, '..');
const ROUTES = join(ROOT, 'app', 'api', 'kite');   // T-2508 R2: the web's Kite handlers, outside the /api/broker proxy

function routeFiles(directory) {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) return routeFiles(path);
    return name === 'route.js' ? [path] : [];
  });
}

describe('broker API MVC boundary', () => {
  afterEach(() => vi.restoreAllMocks());

  it('keeps every broker route as a transport adapter to the feature controller', () => {
    const routes = routeFiles(ROUTES);
    expect(routes.length).toBe(2);   // T-1207: only credentials and login; every other broker call goes through the /api/broker proxy

    const violations = routes.flatMap((path) => {
      const source = readFileSync(path, 'utf8');
      const issues = [];
      if (!source.includes("from '@/lib/server/broker/broker-controller.js'")) issues.push('missing controller');
      if (/\bfetch\s*\(/.test(source)) issues.push('performs upstream I/O');
      if (/\b(?:NextResponse|Response)\.json\s*\(/.test(source)) issues.push('maps HTTP responses');
      const methods = [...source.matchAll(/export\s+(?:const\s+(GET|POST|PUT|PATCH|DELETE)\s*=|(?:async\s+)?function\s+(GET|POST|PUT|PATCH|DELETE)\b)/g)];
      if (!methods.length) issues.push('does not export an HTTP method');
      if (methods.some(() => !/brokerController\.\w+\(/.test(source))) issues.push('does not delegate every method');
      return issues.length ? [`${path}: ${issues.join(', ')}`] : [];
    });

    expect(violations).toEqual([]);
  });

  it('returns only the non-secret credential confirmation fields', () => {
    expect(kiteCredentialsDto({ saved: true, hasApiKey: true, apiKeyHint: 'safe…', api_key: 'fixture-key', api_secret: 'fixture-secret' }))
      .toEqual({ saved: true, hasApiKey: true, apiKeyHint: 'safe…' });
  });

  it('redacts exception details from the browser when saving Kite credentials fails', async () => {
    vi.spyOn(brokerService, 'saveKiteCredentials').mockRejectedValue(new Error('api_secret=fixture-secret; /srv/mia/private.env'));
    const response = await brokerController.saveKiteCredentials({ headers: new Headers({ host: '127.0.0.1:4000', 'x-marketmind-peer': 'local' }), json: async () => ({ api_key: 'k', api_secret: 's' }) });

    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ detail: 'Kite credentials could not be saved because the MarketMind server is unavailable.' });
  });

  it('uses no-store and bounded server-side timeouts for every broker request', async () => {
    const request = vi.fn().mockResolvedValue({
      ok: true, status: 200, json: async () => ({}), headers: { get: () => null },
    });
    const timeout = vi.fn((seconds) => AbortSignal.timeout(seconds));
    const service = createBrokerService({ backendUrl: () => 'http://server:8000', request, timeout });

    await service.saveKiteCredentials({ api_key: 'k', api_secret: 's' });
    expect(request.mock.calls[0][1].cache).toBe('no-store');
    expect(request.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
    expect(timeout).toHaveBeenLastCalledWith(10000);

    await service.getKiteLogin();
    expect(request.mock.calls[1][1]).toMatchObject({ cache: 'no-store', redirect: 'manual' });
    expect(timeout).toHaveBeenLastCalledWith(10000);
  });
});
