// T-1575 (owner 24 Oct: "remove proxies if not needed ... one localhost and one prod env"): the web app is the ONE front
// door, and lib/front-door-routes.json is the one route table. These checks fail when a route handler, rewrite or
// proxied path exists outside that table, or when a removed route comes back.
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { describe, expect, it } from 'vitest';
import nextConfig from '../next.config.js';
import { serviceWritePath } from '../lib/service-write-routes.js';

const require = createRequire(import.meta.url);
const ROUTES = require('../lib/front-door-routes.json');
const { serverBackend, isProxiedPath, proxyTarget } = require('../lib/front-door.cjs');
const WEB = path.resolve(__dirname, '..');

function routeFiles(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(directory, entry.name);
    return entry.isDirectory() ? routeFiles(full) : entry.name === 'route.js' ? [full] : [];
  });
}
const handlerPath = (file) => `/${path.relative(path.join(WEB, 'app'), path.dirname(file)).split(path.sep).join('/')}`;

describe('the one route table', () => {
  it('lists every app/api route handler, and every listed handler exists', () => {
    const onDisk = routeFiles(path.join(WEB, 'app', 'api')).map(handlerPath).sort();
    expect(onDisk).toEqual(ROUTES.handlers.map((h) => h.path).sort());
    for (const h of ROUTES.handlers) {
      expect(h.why.length).toBeGreaterThan(20);
      for (const s of h.services) expect(Object.keys(ROUTES.services)).toContain(s);
    }
  });

  it('T-2508 R2: names no web handler after a proxied service, and every proxy prefix is /api/<its service>', () => {
    const proxied = ROUTES.proxies.map((p) => p.service);
    for (const p of ROUTES.proxies) expect(p.prefix).toBe(`/api/${p.service}`);
    for (const name of Object.keys(ROUTES.services)) expect(ROUTES.services[name].compose).toBe(name);
    const firstSegments = readdirSync(path.join(WEB, 'app', 'api'), { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
    expect(firstSegments.filter((s) => proxied.includes(s))).toEqual([]);
    // a service segment that is not proxied is used only by that service's own handler (market-data's allow-list)
    for (const h of ROUTES.handlers) {
      const seg = h.path.split('/')[2];
      if (seg in ROUTES.services) expect(h.services, h.path).toEqual([seg]);
    }
    expect(ROUTES.server_api).toBeUndefined();
  });

  it('keeps loopback addresses out of the route handlers (they resolve services through lib/front-door.cjs)', () => {
    const offenders = routeFiles(path.join(WEB, 'app', 'api')).filter((f) => /127\.0\.0\.1|localhost/.test(readFileSync(f, 'utf8')));
    expect(offenders).toEqual([]);
  });

  it('builds every rewrite and redirect from the table, and nothing else', async () => {
    const env = { SERVER_INTERNAL_URL: 'http://broker:8000', ORCHESTRATOR_INTERNAL_URL: 'http://ideas:8001', TRACKER_INTERNAL_URL: 'http://trades:8002' };
    const saved = Object.fromEntries(Object.keys(env).map((k) => [k, process.env[k]]));
    Object.assign(process.env, env);
    try {
      const rewrites = await nextConfig.rewrites();
      const proxies = rewrites.filter((r) => /^\/api\/(?:broker|ideas|trades)\//.test(r.source));
      expect(proxies).toEqual([
        { source: '/api/broker/:path*', destination: 'http://broker:8000/:path*' },
        // T-2681: ideas and trades get the address unchanged (their routes live under /api/<service>)
        { source: '/api/ideas/:path*', destination: 'http://ideas:8001/api/ideas/:path*' },
        { source: '/api/trades/:path*', destination: 'http://trades:8002/api/trades/:path*' },
      ]);
      // T-1757: nothing else (the bare same-origin API rewrites to decisions are deleted)
      expect(rewrites).toEqual(proxies);
      expect(ROUTES.desk_frame).toBeUndefined();
      expect(ROUTES.same_origin_api).toBeUndefined();
      const redirects = await nextConfig.redirects();
      expect(redirects.length).toBe(ROUTES.redirects.reduce((n, r) => n + r.sources.length, 0));
    } finally {
      for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    }
  });

});

describe('removed routes stay removed', () => {
  it('/documentation is neither rewritten nor proxied', async () => {
    const rewrites = await nextConfig.rewrites();
    expect(rewrites.some((r) => r.source.startsWith('/documentation'))).toBe(false);
    expect(isProxiedPath('/documentation/readme')).toBe(false);
  });

  it('the data-source selector relay is gone (T-1166: one provider)', () => {
    expect(existsSync(path.join(WEB, 'app/api/data-sources'))).toBe(false);
    expect(ROUTES.handlers.some((h) => h.path === '/api/data-sources')).toBe(false);
  });

  it('there is no third local environment (next dev on :3000, the :3017 preview)', () => {
    const pkg = JSON.parse(readFileSync(path.join(WEB, 'package.json'), 'utf8'));
    expect(Object.keys(pkg.scripts)).not.toContain('dev');
    expect(Object.keys(pkg.scripts)).not.toContain('start');
    expect(readFileSync(path.join(WEB, 'playwright.config.ts'), 'utf8')).not.toMatch(/webServer|npm run dev/);
  });
});

describe('proxied paths and writes', () => {
  it('proxies exactly the table: the three prefixes', () => {
    for (const p of ['/api/broker/news', '/api/ideas', '/api/trades/status']) {
      expect(isProxiedPath(p)).toBe(true);
    }
    // T-1645: the framed Desk's page and root files are not proxied any more; T-1757: nor the bare same-origin API paths
    for (const p of ['/dashboard', '/api/shell/machine', '/api/data-sources', '/mia-backend-x/server', '/unknown.js', '/_next/x.js',
      '/orchestrator-ui/', '/desk-v2.js', '/ui-kpi.js', '/dashboard.css', '/api/operations/board',
      '/api/market/indices', '/api/providers/x', '/api/brokerx/news', '/api/ideasx', '/api/kite/login', '/api/market-data/x',
      // T-2508 R2: the old prefixes and the broker's old /api/<domain> shortcut are removed, not aliased
      '/mia-backend/server/news', '/mia-backend/orchestrator/api/orchestrator/monitor', '/mia-backend/tracker/health/ready',
      '/api/news', '/api/zerodha/holdings', '/api/portfolio', '/api/orchestrator/monitor', '/api/tracker/status']) {
      expect(isProxiedPath(p)).toBe(false);
    }
    expect(proxyTarget('/api/broker')).toEqual(['broker', '']);
    expect(proxyTarget('/api/ideas/monitor')).toEqual(['ideas', 'monitor']);
    expect(proxyTarget('/api/brokerx')).toBeNull();
  });

  it('sends every browser write to the token-attaching route, and reads nowhere', () => {
    expect(serviceWritePath('GET', '/api/broker/news')).toBeNull();
    expect(serviceWritePath('POST', '/api/broker/ai/model/warm')).toBe('/api/service-write/broker/ai/model/warm');
    expect(serviceWritePath('POST', '/api/ideas/alerts/ack')).toBe('/api/service-write/ideas/alerts/ack');
    expect(serviceWritePath('POST', '/api/operations/events')).toBeNull();   // T-1757: no bare same-origin API path
    expect(serviceWritePath('POST', '/mia-backend/orchestrator/api/orchestrator/alerts/ack')).toBeNull();   // T-2508 R2
    expect(serviceWritePath('PUT', '/orchestrator-ui/api/ideas/x')).toBeNull();   // T-1645: no framed Desk page
    expect(serviceWritePath('POST', '/api/shell/machine')).toBeNull();
  });
});

describe('service origins for server-side code', () => {
  it('uses the private Compose service names from the URL settings', () => {
    expect(serverBackend('broker', { SERVER_INTERNAL_URL: 'http://broker:8000/' })).toBe('http://broker:8000');
    expect(serverBackend('ideas', { ORCHESTRATOR_INTERNAL_URL: 'http://ideas:8001' })).toBe('http://ideas:8001');
    expect(serverBackend('trades', { TRACKER_INTERNAL_URL: 'http://trades:8002' })).toBe('http://trades:8002');
    expect(serverBackend('market-data', { INSIGHT_DATA_INTERNAL_URL: 'http://market-data:8004' })).toBe('http://market-data:8004');
    expect(serverBackend('collector', { COLLECTOR_INTERNAL_URL: 'http://collector:8005' })).toBe('http://collector:8005');
  });

  it('falls back to loopback on the port setting (the e2e builds point it at a dead port)', () => {
    expect(serverBackend('broker', {})).toBe('http://127.0.0.1:8000');
    expect(serverBackend('ideas', { ORCHESTRATOR_PORT: '9' })).toBe('http://127.0.0.1:9');
    // T-1598: one URL setting per service; the retired aliases are not read
    expect(serverBackend('broker', { AI_BASE_URL: 'http://127.0.0.1:18080' })).toBe('http://127.0.0.1:8000');
    expect(serverBackend('ideas', { ORCHESTRATOR_URL: 'http://127.0.0.1:18080' })).toBe('http://127.0.0.1:8001');
    expect(serverBackend('trades', { TRACKER_URL: 'http://127.0.0.1:18080' })).toBe('http://127.0.0.1:8002');
  });

  it('knows only the table\'s services and refuses unsafe URLs', () => {
    expect(() => serverBackend('aiad', {})).toThrow(/Unknown/);   // T-1575: no web route reaches the AI service
    expect(() => serverBackend('broker', { SERVER_INTERNAL_URL: 'file:///tmp/service' })).toThrow(/Invalid internal URL/);
    expect(() => serverBackend('broker', { SERVER_INTERNAL_URL: 'http://user:pass@server:8000' })).toThrow(/Invalid internal URL/);
  });

  it('matches the URL settings compose gives the web container', () => {
    const compose = readFileSync(path.join(WEB, '..', '..', 'deploy', 'docker', 'compose.yaml'), 'utf8');
    const web = compose.slice(compose.indexOf('\n  web:'), compose.indexOf('\n  broker:'));
    expect(web).not.toContain('\n  ideas:');   // the slice is the web service's block only
    for (const [name, s] of Object.entries(ROUTES.services)) {
      expect(s.url_env, name).toHaveLength(1);
      expect(web, name).toContain(`${s.url_env[0]}: http://${s.compose}:${s.port}`);
    }
    // T-1598: the web image and container set no alias the web app does not read
    expect(web).not.toMatch(/\b(?:AI_BASE_URL|ORCHESTRATOR_URL|TRACKER_URL|NEXT_PUBLIC_(?:AI_BASE|ORCHESTRATOR|TRACKER)_URL)\b/);
  });
});
