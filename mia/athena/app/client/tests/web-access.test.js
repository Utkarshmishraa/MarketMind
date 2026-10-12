// T-231 / R-075: home Wi-Fi access behind a login. Middleware gate, session tokens, Host allow-list, passcode
// hashing, login rate limit, the LAN gateway's header marking and the Orchestrator proxy mapping.
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import LoginPage from '../app/login/page.jsx';
import { renderToStaticMarkup } from 'react-dom/server';
import { createElement } from 'react';
import {
  GATEWAY_HEADER, LAN_REFUSAL, SESSION_COOKIE, hostRefusal, isLanDeniedPath, isProxiedPath, lanDenialReason, lanRouteRefusal,
  safeNextPath, signSession, verifySession, webAccessConfig,
} from '../lib/web-access.mjs';
import * as completeRoute from '../app/api/broker/kite/complete/route.js';
import * as connectRoute from '../app/api/broker/kite/connect/route.js';
import * as credentialsRoute from '../app/api/broker/kite/credentials/route.js';
import * as diagnosticsRoute from '../app/api/broker/kite/diagnostics/route.js';
import * as disconnectRoute from '../app/api/broker/kite/disconnect/route.js';
import * as loginRoute from '../app/api/broker/kite/login/route.js';
import * as accountsRoute from '../app/api/broker/accounts/route.js';
import * as accountRoute from '../app/api/broker/accounts/[id]/route.js';
import * as importRoute from '../app/api/zerodha/holdings/import/route.js';
import * as syncRoute from '../app/api/zerodha/holdings/sync/route.js';
import { allowedOrigins, crossSiteRefusal } from '../lib/cross-site.js';
import { createLoginLimiter, hashPasscode, passcodeProblem, verifyPasscode } from '../lib/passcode.mjs';
import { createGateway, upstreamHeaders } from '../scripts/lan-gateway.mjs';
import { athenaStreamBaseUrl, orchestratorDashboardUrl } from '../lib/backend-transport.js';
import routes from '../lib/orchestrator-routes.cjs';

const SECRET = 'a'.repeat(64);
const LAN = '192.168.1.20';
const ENV_KEYS = ['MIA_WEB_ACCESS', 'MIA_WEB_ALLOWED_HOSTS', 'MIA_WEB_SESSION_SECRET', 'MIA_WEB_SESSION_HOURS', 'MIA_HOST_GUARD', 'MIA_WEB_PHONE_WRITES'];
const saved = Object.fromEntries(ENV_KEYS.map(k => [k, process.env[k]]));
function setAccess(on = true) {
  Object.assign(process.env, { MIA_WEB_ACCESS: on ? 'on' : 'off', MIA_WEB_ALLOWED_HOSTS: LAN, MIA_WEB_SESSION_SECRET: SECRET, MIA_WEB_SESSION_HOURS: '12' });
}
afterEach(() => { for (const k of ENV_KEYS) { if (saved[k] === undefined) delete process.env[k]; else process.env[k] = saved[k]; } });

function req(pathname, { method = 'GET', lan = false, host, cookie, origin, headers = {} } = {}) {
  const h = new Headers(headers);
  h.set('host', host || (lan ? `${LAN}:3000` : '127.0.0.1:3000'));
  if (lan) h.set(GATEWAY_HEADER, '1');
  if (cookie) h.set('cookie', `${SESSION_COOKIE}=${cookie}`);
  if (origin) h.set('origin', origin);
  return new NextRequest(new URL(pathname, 'http://127.0.0.1:3000'), { method, headers: h });
}
const isNext = (res) => res.headers.get('x-middleware-next') === '1';

describe('middleware: this PC (loopback) keeps today\'s behaviour', () => {
  it('passes pages and API without a login, access on or off', async () => {
    for (const on of [false, true]) {
      setAccess(on);
      expect(isNext(await middleware(req('/dashboard')))).toBe(true);
      expect(isNext(await middleware(req('/api/news')))).toBe(true);
      expect(isNext(await middleware(req('/api/orchestrator/inbox', { method: 'POST', origin: 'http://localhost:3000' })))).toBe(true);
    }
  });
  it('still refuses cross-site writes to /api/* (T-214)', async () => {
    const res = await middleware(req('/api/broker/kite/disconnect', { method: 'POST', origin: 'http://evil.example' }));
    expect(res.status).toBe(403);
  });
  it('sends direct users away from the legacy passcode page when that gate is disabled', async () => {
    setAccess(false);
    const res = await middleware(req('/login', {
      host: 'laptop-33v4igm1.tailfa041a.ts.net', headers: { 'x-forwarded-proto': 'https' },
    }));
    expect(res.status).toBe(307);
    expect(res.headers.get('location')).toBe('https://laptop-33v4igm1.tailfa041a.ts.net/dashboard');
  });
  it('does not accept the LAN origin while access is off', () => {
    setAccess(false);
    expect(allowedOrigins().has(`http://${LAN}:3000`)).toBe(false);
    setAccess(true);
    expect(allowedOrigins().has(`http://${LAN}:3000`)).toBe(true);
  });
});

describe('remote login fallback', () => {
  it('offers a route back to the app when rendered outside middleware', () => {
    const html = renderToStaticMarkup(createElement(LoginPage));
    expect(html).toContain('<a href="/dashboard">Return to MarketMind</a>');
  });
});

describe('middleware: home Wi-Fi requests (through the LAN gateway)', () => {
  it('refuses everything while access is off', async () => {
    setAccess(false);
    expect((await middleware(req('/login', { lan: true }))).status).toBe(403);
  });
  it('without a cookie: pages redirect to /login, API answers 401', async () => {
    setAccess(true);
    const page = await middleware(req('/personal-trades?tab=open', { lan: true }));
    expect(page.status).toBe(303);
    expect(page.headers.get('location')).toMatch(new RegExp(`^http://${LAN}:3000/login\\?`));   // the phone's own host
    const location = new URL(page.headers.get('location'), 'http://x');
    expect(location.pathname).toBe('/login');
    expect(location.searchParams.get('next')).toBe('/personal-trades?tab=open');
    for (const p of ['/api/portfolio', '/mia-backend/athena/health', '/api/orchestrator/inbox', '/orchestrator-ui/dashboard.js', '/workspace.js']) {
      expect((await middleware(req(p, { lan: true }))).status, p).toBe(401);
    }
  });
  it('the login page and login API are reachable without a session', async () => {
    setAccess(true);
    expect(isNext(await middleware(req('/login', { lan: true })))).toBe(true);
    expect(isNext(await middleware(req('/api/web-access/login', { lan: true, method: 'POST', origin: `http://${LAN}:3000` })))).toBe(true);
  });
  it('a valid session cookie passes', async () => {
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    expect(isNext(await middleware(req('/dashboard', { lan: true, cookie: token })))).toBe(true);
    expect(isNext(await middleware(req('/api/news', { lan: true, cookie: token })))).toBe(true);
  });
  it('tampered, foreign-key and expired cookies fail', async () => {
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    const [payload, sig] = token.split('.');
    const forged = `${btoa(JSON.stringify({ v: 1, iat: 0, exp: 4102444800, n: 'x' })).replace(/=+$/, '')}.${sig}`;
    const otherKey = await signSession('b'.repeat(64), { seconds: 3600 });
    const expired = await signSession(SECRET, { now: Date.now() - 7200 * 1000, seconds: 3600 });
    for (const bad of [forged, `${payload}.${sig[0] === 'A' ? 'B' : 'A'}${sig.slice(1)}`, otherKey, expired, 'garbage', `${token}.extra`]) {
      expect((await middleware(req('/api/news', { lan: true, cookie: bad }))).status).toBe(401);
    }
  });
  it('refuses a Host outside the allow-list (DNS rebinding), even with a valid cookie', async () => {
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    for (const host of ['evil.example:3000', 'localhost:3000', '192.168.1.21:3000']) {
      expect((await middleware(req('/dashboard', { lan: true, host, cookie: token }))).status, host).toBe(403);
    }
  });
  it('refuses cross-site writes and WebSocket upgrades from the LAN', async () => {
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    expect((await middleware(req('/api/orchestrator/inbox/x/approve', { lan: true, method: 'POST', cookie: token, origin: 'http://evil.example' }))).status).toBe(403);
    expect((await middleware(req('/mia-backend/athena/ws/portfolio', { lan: true, cookie: token, headers: { upgrade: 'websocket' } }))).status).toBe(403);
  });
  it('T-400.1 / M6: the Kite margins route is refused from the LAN, even with a valid session', async () => {
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    for (const path of ['/mia-backend/athena/broker/kite/margins', '/mia-backend/athena/broker/kite/margins/',
      '/mia-backend/athena//broker/kite/margins', '/mia-backend/athena/broker/kite/%6Dargins',
      '/mia-backend/athena/broker/kite/%256Dargins', '/MIA-BACKEND/athena/broker/kite/MARGINS',
      '/mia-backend/athena/broker/kite/%E0%A4%A']) {
      for (const cookie of [token, undefined]) {
        const res = await middleware(req(path, { lan: true, cookie }));
        expect(res.status, path).toBe(403);
        // T-397: an undecodable spelling is refused with its own reason (it cannot be matched to a route).
        expect((await res.json()).detail).toBe(path.endsWith('%E0%A4%A') ? 'Refused: the address could not be read' : 'Account balances are available on this PC only');
      }
    }
    // Neighbouring routes keep today's behaviour; this PC still reaches the margins route.
    expect(isNext(await middleware(req('/mia-backend/athena/broker/kite/positions', { lan: true, cookie: token })))).toBe(true);
    expect(isNext(await middleware(req('/mia-backend/athena/broker/kite/margins-help', { lan: true, cookie: token })))).toBe(true);
    expect(isNext(await middleware(req('/mia-backend/athena/broker/kite/margins')))).toBe(true);
  });
  it('T-464: compute and maintenance writes are refused from the LAN (http, https, phone writes allowed); reads pass', async () => {
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    const writes = ['/api/backtest/run', '/mia-backend/athena/wealth/backtest/run', '/api/knowledge/sync',
      '/mia-backend/athena/knowledge/sync', '/mia-backend/orchestrator/api/orchestrator/ban-list',
      '/mia-backend/orchestrator/api/orchestrator/ban-list/fetch', '/api/orchestrator/batch/daily',
      '/mia-backend/orchestrator/api/operations/batch'];
    for (const allow of [undefined, 'allow']) {
      if (allow) process.env.MIA_WEB_PHONE_WRITES = allow; else delete process.env.MIA_WEB_PHONE_WRITES;
      for (const proto of ['http', 'https']) {
        for (const path of writes) {
          const res = await middleware(req(path, { lan: true, method: 'POST', cookie: token, origin: `http://${LAN}:3000`,
            headers: { 'x-forwarded-proto': proto } }));
          expect(res.status, `${allow} ${proto} ${path}`).toBe(403);
          // with phone writes allowed, this rule is what refuses it (otherwise the T-290 read-only rule may answer first)
          if (allow) expect((await res.json()).detail).toBe(LAN_REFUSAL.COMPUTE);
        }
      }
    }
    delete process.env.MIA_WEB_PHONE_WRITES;
    expect(lanDenialReason('/api/backtest/runs', 'GET')).toBeNull();
    expect(lanDenialReason('/mia-backend/athena/knowledge/sync/status', 'GET')).toBeNull();
    expect(lanDenialReason('/mia-backend/orchestrator/api/orchestrator/ban-list/state', 'GET')).toBeNull();
    expect(lanDenialReason('/api/backtest/run', 'POST')).toBe(LAN_REFUSAL.COMPUTE);
    expect(lanDenialReason('/mia-backend/athena/wealth/backtest/calibrate', 'POST')).toBe(LAN_REFUSAL.COMPUTE);
  });
  it('a same-site write to a proxied service carries the loopback origin and no gateway mark', async () => {
    process.env.MIA_WEB_PHONE_WRITES = 'allow';   // T-290: phone writes are refused by default (tests/phone-readonly.test.js)
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    const res = await middleware(req('/api/orchestrator/ideas/1/review', { lan: true, method: 'POST', cookie: token, origin: `http://${LAN}:3000` }));
    expect(isNext(res)).toBe(true);
    expect(res.headers.get('x-middleware-request-origin')).toBe('http://127.0.0.1:3000');
    expect(res.headers.get('x-middleware-override-headers')).not.toContain(GATEWAY_HEADER);
  });
});

describe('web-access config and helpers', () => {
  it('stays off unless switched on and fully configured', () => {
    expect(webAccessConfig({ MIA_WEB_ACCESS: 'on', MIA_WEB_ALLOWED_HOSTS: LAN }).enabled).toBe(false);          // no secret
    expect(webAccessConfig({ MIA_WEB_ACCESS: 'on', MIA_WEB_SESSION_SECRET: SECRET }).enabled).toBe(false);       // no host
    expect(webAccessConfig({ MIA_WEB_ACCESS: 'off', MIA_WEB_ALLOWED_HOSTS: LAN, MIA_WEB_SESSION_SECRET: SECRET }).enabled).toBe(false);
    const on = webAccessConfig({ MIA_WEB_ACCESS: 'on', MIA_WEB_ALLOWED_HOSTS: LAN, MIA_WEB_SESSION_SECRET: SECRET, MIA_WEB_SESSION_HOURS: '8' });
    expect(on.enabled).toBe(true);
    expect(on.sessionSeconds).toBe(8 * 3600);
  });
  it('Host allow-list: LAN requests need a configured host; loopback is checked only when MIA_HOST_GUARD is on', () => {
    const config = webAccessConfig({ MIA_WEB_ACCESS: 'on', MIA_WEB_ALLOWED_HOSTS: LAN, MIA_WEB_SESSION_SECRET: SECRET });
    expect(hostRefusal(`${LAN}:3000`, { remote: true, config })).toBeNull();
    expect(hostRefusal('127.0.0.1:3000', { remote: true, config })).toMatch(/not an allowed LAN host/);
    expect(hostRefusal('rebind.example:3000', { remote: false, config })).toBeNull();
    const guarded = { ...config, hostGuard: true };
    expect(hostRefusal('rebind.example:3000', { remote: false, config: guarded })).toMatch(/not allowed/);
    expect(hostRefusal('localhost:3000', { remote: false, config: guarded })).toBeNull();
  });
  it('LAN origin is accepted for writes only when it is an allowed host', () => {
    const allowed = allowedOrigins({ MIA_WEB_ACCESS: 'on', MIA_WEB_ALLOWED_HOSTS: LAN, MIA_WEB_SESSION_SECRET: SECRET });
    expect(crossSiteRefusal({ method: 'POST', origin: `http://${LAN}:3000` }, allowed)).toBeNull();
    expect(crossSiteRefusal({ method: 'POST', origin: 'http://192.168.1.99:3000' }, allowed)).toMatch(/foreign origin/);
    // T-380 mirrored networking: the gateway's own LAN port 3010 is same-site; other ports are not
    expect(crossSiteRefusal({ method: 'POST', origin: `http://${LAN}:3010` }, allowed)).toBeNull();
    expect(crossSiteRefusal({ method: 'POST', origin: `http://${LAN}:4000` }, allowed)).toMatch(/foreign origin/);
  });
  it('session tokens verify and expire', async () => {
    const now = Date.now();
    const token = await signSession(SECRET, { now, seconds: 60 });
    expect(await verifySession(token, SECRET, now + 1000)).toMatchObject({ v: 1 });
    expect(await verifySession(token, SECRET, now + 61000)).toBeNull();
  });
  it('post-login redirect stays on this site', () => {
    expect(safeNextPath('/personal-trades?x=1')).toBe('/personal-trades?x=1');
    for (const bad of ['//evil.example', 'https://evil.example', '/\\evil.example', '/login', '', null]) expect(safeNextPath(bad)).toBe('/dashboard');
  });
  it('classifies proxied paths', () => {
    for (const p of ['/mia-backend/orchestrator/x', '/orchestrator-ui', '/api/orchestrator/inbox', '/api/market/quotes', '/workspace.js']) expect(isProxiedPath(p), p).toBe(true);
    for (const p of ['/api/news', '/dashboard', '/api/web-access/login']) expect(isProxiedPath(p), p).toBe(false);
  });
});

describe('passcode hashing and login rate limit', () => {
  it('stores a salted scrypt hash, never the passcode', async () => {
    const a = await hashPasscode('correct horse 42');
    const b = await hashPasscode('correct horse 42');
    expect(a.algorithm).toBe('scrypt');
    expect(a.salt).not.toBe(b.salt);
    expect(a.hash).not.toBe(b.hash);
    expect(JSON.stringify(a)).not.toContain('correct horse');
    expect(await verifyPasscode('correct horse 42', a)).toBe(true);
    expect(await verifyPasscode('correct horse 43', a)).toBe(false);
    expect(await verifyPasscode('', a)).toBe(false);
    expect(await verifyPasscode('correct horse 42', { ...a, hash: 'AAAA' })).toBe(false);
    expect(await verifyPasscode('correct horse 42', null)).toBe(false);
  });
  it('rejects passcodes that are too short or multi-line', async () => {
    expect(passcodeProblem('12345')).toMatch(/at least 6/);
    expect(passcodeProblem('123456\n7')).toMatch(/single line/);
    await expect(hashPasscode('abc')).rejects.toThrow(/at least 6/);
  });
  it('locks login after 5 failures in 15 minutes, then recovers', () => {
    const limiter = createLoginLimiter({ max: 5, windowMs: 15 * 60 * 1000 });
    const t0 = 1_000_000;
    for (let i = 0; i < 4; i++) limiter.fail(t0 + i);
    expect(limiter.retryAfterSeconds(t0 + 10)).toBe(0);
    limiter.fail(t0 + 5);
    expect(limiter.retryAfterSeconds(t0 + 10)).toBeGreaterThan(800);
    expect(limiter.retryAfterSeconds(t0 + 15 * 60 * 1000 + 10)).toBe(0);
  });
});

describe('LAN gateway', () => {
  it('marks every request and drops a client-supplied mark', () => {
    const h = upstreamHeaders({ host: `${LAN}:3000`, [GATEWAY_HEADER]: '0', 'x-mia-anything': 'x', connection: 'keep-alive', 'x-forwarded-for': '1.2.3.4' });
    expect(h[GATEWAY_HEADER]).toBe('1');
    expect(h['x-mia-anything']).toBeUndefined();
    expect(h.connection).toBeUndefined();
    expect(h['x-forwarded-for']).toBeUndefined();
    expect(h.host).toBe(`${LAN}:3000`);
  });
  it('asks for event streams uncompressed', () => {
    expect(upstreamHeaders({ accept: 'text/event-stream', 'accept-encoding': 'gzip' })['accept-encoding']).toBeUndefined();
    expect(upstreamHeaders({ accept: 'text/html', 'accept-encoding': 'gzip' })['accept-encoding']).toBe('gzip');
  });

  let upstream, gateway, seen;
  beforeAll(async () => {
    upstream = http.createServer((q, s) => { seen = q.headers; s.end('ok'); });
    await new Promise(r => upstream.listen(0, '127.0.0.1', r));
    gateway = createGateway({ upstreamPort: upstream.address().port });
    await new Promise(r => gateway.listen(0, '127.0.0.1', r));
  });
  afterAll(() => { upstream?.close(); gateway?.close(); });
  it('forwards to the client with the mark; refuses WebSocket upgrades', async () => {
    const port = gateway.address().port;
    const body = await new Promise((resolve, reject) => {
      http.get({ host: '127.0.0.1', port, path: '/dashboard', headers: { host: `${LAN}:3000`, [GATEWAY_HEADER]: '0' } }, res => {
        let text = ''; res.on('data', c => { text += c; }); res.on('end', () => resolve(text));
      }).on('error', reject);
    });
    expect(body).toBe('ok');
    expect(seen[GATEWAY_HEADER]).toBe('1');
    const status = await new Promise((resolve) => {
      const r = http.request({ host: '127.0.0.1', port, path: '/mia-backend/athena/ws/scan-status', headers: { connection: 'Upgrade', upgrade: 'websocket' } });
      r.on('response', res => resolve(res.statusCode));
      r.on('upgrade', () => resolve(101));
      r.on('error', () => resolve('closed'));
      r.end();
    });
    expect(status).toBe(403);
  });
});

describe('Orchestrator dashboard through :3000', () => {
  const rewrites = routes.orchestratorRewrites('http://127.0.0.1:8001/');
  const find = (source) => rewrites.find(r => r.source === source)?.destination;
  it('maps the page, its files and its API prefixes to the Orchestrator', () => {
    expect(find('/orchestrator-ui')).toBe('http://127.0.0.1:8001/');
    expect(find('/orchestrator-ui/:path*')).toBe('http://127.0.0.1:8001/:path*');
    expect(find('/api/orchestrator/:path*')).toBe('http://127.0.0.1:8001/api/orchestrator/:path*');
    expect(find('/api/operations/:path*')).toBe('http://127.0.0.1:8001/api/operations/:path*');
    expect(find('/api/market/:path*')).toBe('http://127.0.0.1:8001/api/market/:path*');
    expect(find('/workspace.js')).toBe('http://127.0.0.1:8001/workspace.js');
  });
  it('covers every script the dashboard page loads', () => {
    const html = fs.readFileSync(path.resolve(__dirname, '../../../../orchestrator/dashboard/index.html'), 'utf8');
    const files = [...html.matchAll(/(?:src|href)="\/?([a-z-]+\.(?:js|css))"/g)].map(m => m[1]);
    expect(files.length).toBeGreaterThan(5);
    for (const f of files) expect(routes.ROOT_FILES, f).toContain(f);
  });
  it('no proxied prefix collides with a route handler or page of this app', () => {
    const apiDirs = fs.readdirSync(path.resolve(__dirname, '../app/api'));
    for (const prefix of routes.API_PREFIXES) expect(apiDirs, prefix).not.toContain(prefix.split('/')[2]);
    const pages = fs.readdirSync(path.resolve(__dirname, '../app'));
    expect(pages).not.toContain('orchestrator-ui');
    expect(fs.existsSync(path.resolve(__dirname, '../public/workspace.js'))).toBe(false);
  });
  it('dashboard and streams: direct on this PC, same origin over the Wi-Fi', () => {
    expect(orchestratorDashboardUrl({ hostname: '127.0.0.1', origin: 'http://127.0.0.1:3000' })).toBe('http://127.0.0.1:8001');
    expect(orchestratorDashboardUrl({ hostname: LAN, origin: `http://${LAN}:3000` })).toBe(`http://${LAN}:3000/orchestrator-ui`);
    expect(athenaStreamBaseUrl({ hostname: 'localhost', protocol: 'http:' })).toBe('http://localhost:8000');
    expect(athenaStreamBaseUrl({ hostname: LAN, protocol: 'http:' })).toBe('/mia-backend/athena');
  });
});

// T-397 must-fix 1: credentials, connection control, account writes, imports, margins and diagnostics are refused for
// every request marked by the LAN gateway, over HTTP and over HTTPS, with phone writes allowed and a valid session.
describe('T-397: the server refuses credential and account requests from the LAN (HTTP and HTTPS)', () => {
  const ANY = [
    ['GET', '/broker/kite/margins'], ['GET', '/broker/kite/diagnostics'], ['GET', '/broker/kite/login'],
    ['POST', '/broker/kite/credentials'], ['POST', '/broker/kite/complete'], ['POST', '/broker/kite/connect'],
    ['POST', '/broker/kite/disconnect'], ['POST', '/broker/kite/ws-start'],
  ];
  const WRITES = [
    ['POST', '/broker/accounts'], ['PUT', '/broker/accounts/acc1/activate'], ['PATCH', '/broker/accounts/acc1'],
    ['DELETE', '/broker/accounts/acc1'], ['POST', '/zerodha/holdings/import'], ['POST', '/zerodha/holdings/sync'],
    ['POST', '/zerodha/portfolio/p1/import-csv'],
  ];
  const PREFIXES = ['/mia-backend/athena', '/api'];
  const SCHEMES = ['http', 'https'];

  async function lanCall(method, pathname, proto, token) {
    return middleware(req(pathname, { lan: true, method, cookie: token, origin: `${proto}://${LAN}:3000`, headers: { 'x-forwarded-proto': proto } }));
  }

  it('403 for every credential, connection and account route, both prefixes, both schemes, writes allowed, logged in', async () => {
    process.env.MIA_WEB_PHONE_WRITES = 'allow';   // even with phone writes lifted (the old HTTPS hole)
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    for (const [method, inner] of [...ANY, ...WRITES]) {
      for (const prefix of PREFIXES) {
        for (const proto of SCHEMES) {
          for (const cookie of [token, undefined]) {
            const res = await lanCall(method, `${prefix}${inner}`, proto, cookie);
            expect(res.status, `${proto} ${method} ${prefix}${inner}`).toBe(403);
            expect((await res.json()).detail).toMatch(/this PC only/);
          }
        }
      }
    }
  });

  it('also refuses encoded, re-cased and doubled-slash spellings and the Kite callback page', async () => {
    process.env.MIA_WEB_PHONE_WRITES = 'allow';
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    for (const [method, p] of [['POST', '/MIA-BACKEND/athena/broker/kite/CREDENTIALS'], ['POST', '/mia-backend/athena//broker/kite/%63omplete'],
      ['GET', '/api/broker/kite/%2564iagnostics'], ['POST', '/api/broker/kite/disconnect/'], ['GET', '/kite-callback'],
      ['GET', '/kite-callback?request_token=fixture&status=success']]) {
      for (const proto of SCHEMES) {
        const res = await lanCall(method, p, proto, token);
        expect(res.status, `${proto} ${method} ${p}`).toBe(403);
      }
    }
  });

  it('read-only neighbours keep working from the LAN; this PC keeps every route', async () => {
    process.env.MIA_WEB_PHONE_WRITES = 'allow';
    setAccess(true);
    const token = await signSession(SECRET, { seconds: 3600 });
    for (const p of ['/mia-backend/athena/broker/kite/status', '/mia-backend/athena/broker/accounts', '/api/broker/accounts',
      '/mia-backend/athena/broker/kite/positions', '/mia-backend/athena/zerodha/holdings/sync']) {
      expect(isNext(await middleware(req(p, { lan: true, cookie: token }))), p).toBe(true);
    }
    for (const [method, inner] of [...ANY, ...WRITES]) {
      const res = await middleware(req(`/mia-backend/athena${inner}`, { method, origin: 'http://127.0.0.1:3000' }));
      expect(isNext(res), `PC ${method} ${inner}`).toBe(true);
    }
    expect(isNext(await middleware(req('/kite-callback')))).toBe(true);
  });

  it('lanDenialReason / isLanDeniedPath classify by path and method', () => {
    expect(lanDenialReason('/mia-backend/athena/broker/kite/margins')).toBe('Account balances are available on this PC only');
    expect(lanDenialReason('/api/broker/kite/credentials', 'POST')).toBe(LAN_REFUSAL.KITE);
    expect(lanDenialReason('/api/broker/accounts', 'GET')).toBeNull();
    expect(lanDenialReason('/api/broker/accounts', 'POST')).toBe(LAN_REFUSAL.ACCOUNTS);
    expect(lanDenialReason('/api/broker/kite/status')).toBeNull();
    expect(lanDenialReason('/settings')).toBeNull();
    expect(isLanDeniedPath('/mia-backend/athena/broker/kite/%E0%A4%A')).toBe(true);
  });

  it('the route handlers refuse a gateway-marked request themselves (defence in depth) without calling Athena', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    try {
      const mark = (url, init = {}) => new Request(url, { ...init, headers: { [GATEWAY_HEADER]: '1', 'x-forwarded-proto': 'https', 'content-type': 'application/json' } });
      const base = 'http://127.0.0.1:3000';
      const calls = [
        [credentialsRoute.POST, mark(`${base}/api/broker/kite/credentials`, { method: 'POST', body: '{"api_key":"fixture","api_secret":"fixture"}' })],
        [completeRoute.POST, mark(`${base}/api/broker/kite/complete`, { method: 'POST', body: '{"request_token":"fixture"}' })],
        [connectRoute.POST, mark(`${base}/api/broker/kite/connect`, { method: 'POST', body: '{}' })],
        [diagnosticsRoute.GET, mark(`${base}/api/broker/kite/diagnostics`)],
        [disconnectRoute.POST, mark(`${base}/api/broker/kite/disconnect`, { method: 'POST' })],
        [loginRoute.GET, mark(`${base}/api/broker/kite/login`)],
        [accountsRoute.POST, mark(`${base}/api/broker/accounts`, { method: 'POST', body: '{}' })],
        [importRoute.POST, mark(`${base}/api/zerodha/holdings/import`, { method: 'POST', body: '{}' })],
        [syncRoute.POST, mark(`${base}/api/zerodha/holdings/sync`, { method: 'POST' })],
      ];
      for (const [handler, request] of calls) {
        const res = await handler(request, { params: { id: 'acc1' } });
        expect(res.status, request.url).toBe(403);
      }
      for (const name of ['PUT', 'PATCH', 'DELETE']) {
        const res = await accountRoute[name](mark(`${base}/api/broker/accounts/acc1`, { method: name, body: name === 'PATCH' ? '{}' : undefined }), { params: { id: 'acc1' } });
        expect(res.status, name).toBe(403);
      }
      expect(fetchMock).not.toHaveBeenCalled();
      expect(lanRouteRefusal(new Request(`${base}/api/broker/kite/complete`))).toBeNull();   // this PC: no refusal
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
