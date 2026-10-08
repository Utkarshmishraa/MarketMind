import { afterEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { GATEWAY_HEADER, SESSION_COOKIE, signSession } from '../lib/web-access.mjs';
import { ATHENA_PROXY_PATH, backendUrl } from '../lib/backend-transport.js';
import { getTickerScanStatus } from '../lib/api-client.js';
import { scanStatusError } from '../components/dashboard/useDashboardData.js';

// CURRENT_STATE 7 Oct: "Scan status unavailable" seen over LAN, cause unconfirmed. These tests pin down the request path
// (no URL or allow-list defect) and that the banner now names the reason instead of a bare "unavailable".
// SIMULATED requests only.
const SECRET = 'c'.repeat(64);
const LAN = '192.168.1.20';
const ENV_KEYS = ['MIA_WEB_ACCESS', 'MIA_WEB_ALLOWED_HOSTS', 'MIA_WEB_SESSION_SECRET', 'MIA_WEB_SESSION_HOURS', 'MIA_HOST_GUARD', 'MIA_WEB_PHONE_WRITES'];
const saved = Object.fromEntries(ENV_KEYS.map(k => [k, process.env[k]]));
afterEach(() => {
  for (const k of ENV_KEYS) { if (saved[k] === undefined) delete process.env[k]; else process.env[k] = saved[k]; }
  vi.unstubAllGlobals();
});
const lanOn = () => Object.assign(process.env, { MIA_WEB_ACCESS: 'on', MIA_WEB_ALLOWED_HOSTS: LAN, MIA_WEB_SESSION_SECRET: SECRET, MIA_WEB_SESSION_HOURS: '12' });
function lanReq(pathname, { method = 'GET', cookie } = {}) {
  const h = new Headers({ host: `${LAN}:3010`, origin: `http://${LAN}:3010`, [GATEWAY_HEADER]: '1' });
  if (cookie) h.set('cookie', `${SESSION_COOKIE}=${cookie}`);
  return new NextRequest(new URL(pathname, 'http://127.0.0.1:3000'), { method, headers: h });
}
const SCAN_STATUS = '/mia-backend/athena/tickers/scan/status';

describe('scan status over the LAN gateway: the request path', () => {
  it('the browser calls a same-origin relative URL (never 127.0.0.1:8000)', () => {
    expect(backendUrl('/api/tickers/scan/status', ATHENA_PROXY_PATH)).toBe(SCAN_STATUS);
  });
  it('a logged-in LAN GET passes the gate and is proxied (gateway mark removed, loopback origin)', async () => {
    lanOn();
    const res = await middleware(lanReq(SCAN_STATUS, { cookie: await signSession(SECRET, { seconds: 3600 }) }));
    expect(res.headers.get('x-middleware-next')).toBe('1');
    expect(res.headers.get('x-middleware-override-headers')).not.toContain(GATEWAY_HEADER);
  });
  it('without a valid LAN login the same GET answers 401 "Login required" (one cause of the banner)', async () => {
    lanOn();
    const res = await middleware(lanReq(SCAN_STATUS));
    expect(res.status).toBe(401);
    expect((await res.json()).detail).toBe('Login required');
  });
  it('the scan WRITE (run) stays refused on the plain-HTTP LAN page, logged in or not', async () => {
    lanOn();
    const res = await middleware(lanReq('/mia-backend/athena/tickers/scan/run', { method: 'POST', cookie: await signSession(SECRET, { seconds: 3600 }) }));
    expect(res.status).toBe(403);
  });
});

describe('scan status banner names the reason', () => {
  it('getTickerScanStatus keeps the gate/service detail and the HTTP status', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 401, json: async () => ({ detail: 'Login required' }) })));
    await expect(getTickerScanStatus()).rejects.toThrow('Login required (HTTP 401)');
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 502, json: async () => { throw new Error('not json'); } })));
    await expect(getTickerScanStatus()).rejects.toThrow('Failed to fetch ticker scan status (HTTP 502)');
  });
  it('scanStatusError: login, gateway, timeout and network failures read differently', () => {
    expect(scanStatusError(new Error('Login required (HTTP 401)'))).toBe('Scan status unavailable: Login required (HTTP 401)');
    expect(scanStatusError(Object.assign(new Error('x'), { name: 'AbortError' }))).toBe('Scan status unavailable: timed out');
    expect(scanStatusError(new TypeError('Failed to fetch'))).toMatch(/network error/);
    expect(scanStatusError(null)).toBe('Scan status unavailable');
  });
});
