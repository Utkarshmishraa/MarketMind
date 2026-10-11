import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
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
    expect(brokerResponseDto({ accessToken: 'hidden', result: { request_token: 'hidden', ok: true } }))
      .toEqual({ result: { ok: true } });
  });
});
