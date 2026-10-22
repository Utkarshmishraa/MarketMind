import { describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { hostRefusal } from '../lib/host-guard.mjs';

const request = (pathname, {method = 'GET', host = 'localhost:3000', origin, site = 'same-origin'} = {}) => {
  const headers = new Headers({host, 'sec-fetch-site': site});
  if (origin) headers.set('origin', origin);
  return new NextRequest(new URL(pathname, `http://${host}`), {method, headers});
};

describe('app access through localhost and private Tailscale Serve', () => {
  it('allows same-origin owner writes through the tailnet hostname', async () => {
    const response = await middleware(request('/api/orchestrator/inbox', {
      method: 'POST', host: 'laptop.ts.net', origin: 'https://laptop.ts.net',
    }));
    // T-1190: allowed, and sent to the Node proxy that attaches the service token server-side
    expect(response.status).toBe(200);
    expect(response.headers.get('x-middleware-rewrite')).toBe('http://laptop.ts.net/api/service-write/orchestrator/api/orchestrator/inbox');
  });

  it('keeps rejecting cross-site writes', async () => {
    const response = await middleware(request('/api/broker/kite/disconnect', {
      method: 'POST', host: 'laptop.ts.net', origin: 'https://evil.example', site: 'cross-site',
    }));
    expect(response.status).toBe(403);
  });

  it('accepts private ts.net Host values when the optional host guard is enabled', () => {
    expect(hostRefusal('laptop.ts.net', {MIA_HOST_GUARD: 'on'})).toBeNull();
    expect(hostRefusal('untrusted.example', {MIA_HOST_GUARD: 'on'})).toMatch(/not allowed/);
  });

  it('rewrites the same-origin browser Origin for the loopback backend proxy', async () => {
    const response = await middleware(request('/api/orchestrator/session/mode', {
      host: 'laptop.ts.net', origin: 'https://laptop.ts.net',
    }));
    expect(response.headers.get('x-middleware-override-headers')).toContain('origin');
    expect(response.headers.get('x-middleware-request-origin')).toBe('http://127.0.0.1:3000');
  });
});
