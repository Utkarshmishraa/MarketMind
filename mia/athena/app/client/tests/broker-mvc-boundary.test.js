import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { brokerController } from '../lib/server/broker/broker-controller.js';
import { brokerService } from '../lib/server/broker/broker-service.server.js';
import { createBrokerService } from '../lib/server/broker/broker-service.server.js';
import { brokerAccountDto, brokerResponseDto, kiteStatusDto } from '../lib/server/broker/broker-dto.js';

const ROOT = join(__dirname, '..');
const ROUTES = join(ROOT, 'app', 'api', 'broker');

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
    expect(routes.length).toBeGreaterThanOrEqual(9);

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

  it('maps account and Kite responses to safe DTOs without losing useful errors', () => {
    expect(brokerAccountDto({ id: 'fixture', nickname: 'Primary', broker: 'zerodha', api_secret: 'hidden' }))
      .toEqual({ id: 'fixture', nickname: 'Primary', broker: 'zerodha' });
    expect(brokerAccountDto({ detail: 'Account unavailable', access_token: 'hidden' }))
      .toEqual({ detail: 'Account unavailable' });
    expect(kiteStatusDto({ connected: true, hasApiKey: true, apiKeyHint: 'safe…', apiKey: 'fixture-secret' }))
      .toMatchObject({ connected: true, hasApiKey: true, apiKeyHint: 'safe…' });
    // T-839: the connected-since time survives the DTO (the live chip read null); a non-date is dropped
    expect(kiteStatusDto({ connected: true, connectedSince: '2026-10-17T11:02:00+05:30' }).connectedSince)
      .toBe('2026-10-17T11:02:00+05:30');
    expect(kiteStatusDto({ connected: true, connectedSince: 'soon' }).connectedSince).toBeNull();
    expect(brokerResponseDto({ accessToken: 'hidden', connected: true, user_id: 'fixture', result: { request_token: 'hidden', ok: true } }))
      .toEqual({ connected: true, user_id: 'fixture' });
  });

  it('redacts exception details from the browser when Kite token completion fails', async () => {
    vi.spyOn(brokerService, 'completeKite').mockRejectedValue(new Error('request_token=fixture-token; /srv/mia/private.env'));
    const response = await brokerController.completeKite({ json: async () => ({ request_token: 'fixture-token' }) });

    expect(response.status).toBe(502);
    expect(await response.json()).toEqual({ detail: 'Kite authentication could not be completed.' });
  });

  it('uses no-store and bounded server-side timeouts for every broker request', async () => {
    const request = vi.fn().mockResolvedValue({
      ok: true, status: 200, json: async () => ({}), headers: { get: () => null },
    });
    const timeout = vi.fn((seconds) => AbortSignal.timeout(seconds));
    const service = createBrokerService({ backendUrl: () => 'http://athena:8000', request, timeout });

    await service.getKiteStatus();
    expect(request.mock.calls[0][1].cache).toBe('no-store');
    expect(request.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
    expect(timeout).toHaveBeenLastCalledWith(10000);

    await service.getKiteLogin();
    expect(request.mock.calls[1][1]).toMatchObject({ cache: 'no-store', redirect: 'manual' });
    expect(timeout).toHaveBeenLastCalledWith(10000);

    await service.completeKite({ request_token: 'fixture' });
    expect(timeout).toHaveBeenLastCalledWith(20000);
  });
});
