// T-490 / T-367: DNS rebinding through the app entry (Docker publishes only 127.0.0.1:3300), Origin laundering on the
// proxied backend paths, and Athena's "not the live machine" refusal reaching the user. Fixture values only.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { hostRefusal } from '../lib/host-guard.mjs';
import { GET as kiteLogin } from '../app/api/broker/kite/login/route.js';
import { POST as saveCredentialsRoute } from '../app/api/broker/kite/credentials/route.js';
import { POST as completeRoute } from '../app/api/broker/kite/complete/route.js';

const REFUSAL = 'Kite login is blocked on this machine: it is a development PC (MARKETMIND_ROLE). Log in on the live machine only.';

const request = (pathname, { method = 'GET', host = '127.0.0.1:3300', origin, site } = {}) => {
  const headers = new Headers({ host });
  if (site) headers.set('sec-fetch-site', site);
  if (origin) headers.set('origin', origin);
  return new NextRequest(new URL(pathname, `http://${host}`), { method, headers });
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe('host guard is on by default (DNS rebinding)', () => {
  it('refuses a rebinding page whose Origin equals its own foreign Host, for reads and writes', async () => {
    vi.stubEnv('MIA_HOST_GUARD', '');
    const write = await middleware(request('/mia-backend/athena/broker/kite/credentials', {
      method: 'POST', host: 'rebind.example:3300', origin: 'http://rebind.example:3300', site: 'same-origin',
    }));
    expect(write.status).toBe(403);
    const read = await middleware(request('/mia-backend/athena/broker/kite/margins', {
      host: 'rebind.example:3300', site: 'same-origin',
    }));
    expect(read.status).toBe(403);
  });

  it('keeps loopback, the private tailnet name and configured hosts working', () => {
    expect(hostRefusal('127.0.0.1:3300', {})).toBeNull();
    expect(hostRefusal('localhost:3300', {})).toBeNull();
    expect(hostRefusal('[::1]:3300', {})).toBeNull();
    expect(hostRefusal('utkarsh-1.tailfa041a.ts.net', {})).toBeNull();
    expect(hostRefusal('desk.home', { MIA_ALLOWED_HOSTS: 'desk.home' })).toBeNull();
    expect(hostRefusal('rebind.example', {})).toMatch(/not allowed/);
    expect(hostRefusal('ts.net.evil.example', {})).toMatch(/not allowed/);
  });

  it('can only be turned off explicitly', () => {
    expect(hostRefusal('rebind.example', { MIA_HOST_GUARD: 'off' })).toBeNull();
    expect(hostRefusal('rebind.example', { MIA_HOST_GUARD: 'maybe' })).toMatch(/not allowed/);
  });
});

describe('proxied backend writes are checked before the Origin rewrite', () => {
  it('refuses a foreign Origin on /mia-backend even without Sec-Fetch-Site (older browsers)', async () => {
    const response = await middleware(request('/mia-backend/athena/broker/kite/complete', {
      method: 'POST', origin: 'http://evil.example',
    }));
    expect(response.status).toBe(403);
    expect(response.headers.get('x-middleware-request-origin')).toBeNull();
  });

  it('still rewrites a same-origin write for the backend', async () => {
    const response = await middleware(request('/mia-backend/orchestrator/api/orchestrator/inbox', {
      method: 'POST', host: 'laptop.ts.net', origin: 'https://laptop.ts.net', site: 'same-origin',
    }));
    expect(response.headers.get('x-middleware-next')).toBe('1');
    expect(response.headers.get('x-middleware-request-origin')).toBe('http://127.0.0.1:3000');
  });
});

describe("Athena's live-machine refusal reaches the user in plain words", () => {
  const refused = () => vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: REFUSAL }), { status: 403 }));

  it('save credentials shows the reason instead of "check both values"', async () => {
    vi.stubGlobal('fetch', refused());
    const res = await saveCredentialsRoute(new Request('http://127.0.0.1:3300/api/broker/kite/credentials', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ api_key: 'fixturekey123456', api_secret: 'fixture-secret' }),
    }));
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ detail: REFUSAL });
  });

  it('the login redirect goes back to Settings with its own code', async () => {
    vi.stubGlobal('fetch', refused());
    const res = await kiteLogin(new Request('http://127.0.0.1:3300/api/broker/kite/login'));
    expect(res.status).toBe(303);
    expect(res.headers.get('location')).toBe('/settings?kite_error=not_live_machine');
  });

  it('the token completion passes the reason through', async () => {
    vi.stubGlobal('fetch', refused());
    const res = await completeRoute(new Request('http://127.0.0.1:3300/api/broker/kite/complete', {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ request_token: 'rt-fixture' }),
    }));
    expect(res.status).toBe(403);
    expect((await res.json()).detail).toBe(REFUSAL);
  });
});
