import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { serverBackend, serverBackendRequestOptions, serverBackendUrl } from '../lib/server-backends.js';

const clientRoot = process.cwd();

function routeFiles(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const fullPath = path.join(directory, entry.name);
    return entry.isDirectory() ? routeFiles(fullPath) : entry.name === 'route.js' ? [fullPath] : [];
  });
}

describe('server-side backend origins', () => {
  it('uses private Compose service names from internal URL settings', () => {
    expect(serverBackend('athena', { ATHENA_INTERNAL_URL: 'http://athena:8000/' })).toBe('http://athena:8000');
    expect(serverBackend('orchestrator', { ORCHESTRATOR_INTERNAL_URL: 'http://orchestrator:8001' }))
      .toBe('http://orchestrator:8001');
    expect(serverBackend('tracker', { TRACKER_INTERNAL_URL: 'http://tracker:8002' })).toBe('http://tracker:8002');
    expect(serverBackend('insightData', { INSIGHT_DATA_INTERNAL_URL: 'http://insight-data:8004' }))
      .toBe('http://insight-data:8004');
    expect(serverBackend('aiad', { AIAD_INTERNAL_URL: 'http://aiad-api:8766' })).toBe('http://aiad-api:8766');
  });

  it('preserves localhost defaults and existing port/base URL overrides', () => {
    expect(serverBackend('athena', {})).toBe('http://127.0.0.1:8000');
    expect(serverBackend('orchestrator', { ORCHESTRATOR_PORT: '18001' })).toBe('http://127.0.0.1:18001');
    expect(serverBackend('tracker', {})).toBe('http://127.0.0.1:8002');
    expect(serverBackend('insightData', {})).toBe('http://127.0.0.1:8004');
    expect(serverBackend('collector', {})).toBe('http://127.0.0.1:8005');
    expect(serverBackend('aiad', {})).toBe('http://127.0.0.1:8766');
    expect(serverBackend('orchestrator', { ORCHESTRATOR_URL: 'http://orchestrator:8001' }))
      .toBe('http://orchestrator:8001');
    expect(serverBackend('tracker', { TRACKER_URL: 'http://tracker:8002' })).toBe('http://tracker:8002');
    expect(serverBackend('aiad', { AIAD_URL: 'http://aiad-api:8766' })).toBe('http://aiad-api:8766');
    expect(serverBackend('athena', { AI_BASE_URL: 'http://127.0.0.1:18080' }))
      .toBe('http://127.0.0.1:18080');
    expect(serverBackend('athena', { AI_SERVICE_URL: 'http://127.0.0.1:18081' }))
      .toBe('http://127.0.0.1:18081');
    expect(serverBackend('athena', { NEXT_PUBLIC_AI_BASE_URL: 'http://127.0.0.1:18082' }))
      .toBe('http://127.0.0.1:18082');
  });

  it('builds request targets without losing encoded query strings', () => {
    expect(serverBackendUrl('insightData', '/api/market/indices?symbols=NIFTY%2050', {
      INSIGHT_DATA_INTERNAL_URL: 'http://insight-data:8004',
    })).toBe('http://insight-data:8004/api/market/indices?symbols=NIFTY%2050');
    expect(serverBackendRequestOptions('athena', '/health?ready=1', 'GET', undefined, {
      ATHENA_INTERNAL_URL: 'http://athena:8000',
    })).toMatchObject({ protocol: 'http:', hostname: 'athena', port: 8000, path: '/health?ready=1', method: 'GET' });
  });

  it('rejects unsupported or credential-bearing internal URLs', () => {
    expect(() => serverBackend('athena', { ATHENA_INTERNAL_URL: 'file:///tmp/service' })).toThrow(/Invalid internal URL/);
    expect(() => serverBackend('athena', { ATHENA_INTERNAL_URL: 'http://user:pass@athena:8000' }))
      .toThrow(/Invalid internal URL/);
  });

  it('keeps backend loopback addresses out of server API route implementations', () => {
    const routes = routeFiles(path.join(clientRoot, 'app', 'api'));
    const violations = routes.filter((file) => /127\.0\.0\.1|localhost/.test(readFileSync(file, 'utf8')));
    expect(violations.map((file) => path.relative(clientRoot, file))).toEqual([]);
  });
});
