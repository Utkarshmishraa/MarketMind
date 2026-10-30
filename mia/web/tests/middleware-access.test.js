import { describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { hostRefusal, LOOPBACK_WRITE_HEADER } from '../lib/host-guard.mjs';
import { createWriteProxyService } from '../lib/server/service-write/write-proxy-service.server.js';

const request = (pathname, {method = 'GET', host = 'localhost:3000', origin, site = 'same-origin'} = {}) => {
  const headers = new Headers({host, 'sec-fetch-site': site});
  if (origin) headers.set('origin', origin);
  return new NextRequest(new URL(pathname, `http://${host}`), {method, headers});
};

describe('app access through localhost and private Tailscale Serve', () => {
  it('allows same-origin writes from this PC (live :4000, local :3000) and sends them to the token proxy', async () => {
    for (const host of ['127.0.0.1:4000', 'localhost:3000']) {
      const response = await middleware(request('/mia-backend/orchestrator/api/orchestrator/inbox/1/approve', {
        method: 'POST', host, origin: `http://${host}`,
      }));
      expect(response.status).toBe(200);
      expect(new URL(response.headers.get('x-middleware-rewrite')).pathname).toBe('/api/service-write/orchestrator/api/orchestrator/inbox/1/approve');
    }
  });

  // T-1768: only the PC itself writes; the tailnet host (the phone) is view only
  it.each([
    ['POST', '/mia-backend/orchestrator/api/orchestrator/inbox/1/approve'],
    ['POST', '/mia-backend/tracker/api/personal-trades/1/close'],
    ['DELETE', '/mia-backend/server/broker/kite/session'],
    ['PATCH', '/mia-backend/orchestrator/api/orchestrator/alerts/ack'],
    ['POST', '/api/service-write/orchestrator/api/orchestrator/inbox/1/approve'],
  ])('refuses %s %s from the Tailscale host with a clear view-only answer', async (method, path) => {
    const response = await middleware(request(path, {method, host: 'utkarsh-1.tailfa041a.ts.net', origin: 'https://utkarsh-1.tailfa041a.ts.net'}));
    expect(response.status).toBe(403);
    expect(await response.json()).toEqual({detail: 'View only from this device'});
  });

  it('lets the owner write through the Tailscale link (Serve adds the signed-in login; owner 25 Oct)', async () => {
    const host = 'utkarsh-1.tailfa041a.ts.net';
    const req = request('/mia-backend/orchestrator/api/orchestrator/inbox/1/approve', {method: 'POST', host, origin: `https://${host}`});
    req.headers.set('tailscale-user-login', 'owner@example.com');
    expect((await middleware(req)).status).not.toBe(403);
  });

  it('refuses a loopback Host that came through Tailscale Serve', async () => {
    const req = request('/mia-backend/orchestrator/api/orchestrator/inbox/1/approve', {method: 'POST', host: '127.0.0.1:4000', origin: 'http://127.0.0.1:4000'});
    req.headers.set('tailscale-user-login', 'owner@example.com');
    expect((await middleware(req)).status).toBe(403);
  });

  it('lets the phone read and ask the AI (not a trading write)', async () => {
    const host = 'utkarsh-1.tailfa041a.ts.net';
    expect((await middleware(request('/mia-backend/orchestrator/api/orchestrator/inbox', {host}))).status).toBe(200);
    for (const path of ['/api/orchestrator/desk/ai/ask', '/mia-backend/orchestrator/api/orchestrator/ask', '/mia-backend/server/knowledge/ask', '/mia-backend/server/broker/kite/complete']) {
      expect((await middleware(request(path, {method: 'POST', host, origin: `https://${host}`}))).status).toBe(200);
    }
  });

  it('strips a browser-supplied loopback marker on every path', async () => {
    for (const path of ['/mia-backend/orchestrator/api/orchestrator/inbox/1/approve', '/api/service-write/orchestrator/x']) {
      const req = request(path, {method: 'POST', host: '127.0.0.1:4000', origin: 'http://127.0.0.1:4000'});
      req.headers.set(LOOPBACK_WRITE_HEADER, '1');
      const response = await middleware(req);
      expect(response.headers.get('x-middleware-override-headers')).not.toContain(LOOPBACK_WRITE_HEADER);
      expect(response.headers.get(`x-middleware-request-${LOOPBACK_WRITE_HEADER}`)).toBeNull();
    }
  });

  it('the write proxy marks only a write from this PC, never trusting a browser copy', async () => {
    const forwarded = async (headers) => {
      const upstream = vi.fn().mockResolvedValue(new Response('{}', {status: 202}));
      const service = createWriteProxyService({backendUrl: () => 'http://decisions:8001', request: upstream, tokenHeaders: () => ({})});
      await service.forward('orchestrator', 'api/orchestrator/inbox/1/approve', '', 'POST', new Headers(headers), new ArrayBuffer(0));
      return upstream.mock.calls[0][1].headers.get(LOOPBACK_WRITE_HEADER);
    };
    expect(await forwarded({host: '127.0.0.1:4000'})).toBe('1');
    expect(await forwarded({host: 'utkarsh-1.tailfa041a.ts.net', [LOOPBACK_WRITE_HEADER]: '1'})).toBeNull();
    expect(await forwarded({host: 'localhost:3000', 'tailscale-user-login': 'owner@example.com'})).toBeNull();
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
    const response = await middleware(request('/mia-backend/orchestrator/api/orchestrator/session/mode', {
      host: 'laptop.ts.net', origin: 'https://laptop.ts.net',
    }));
    expect(response.headers.get('x-middleware-override-headers')).toContain('origin');
    expect(response.headers.get('x-middleware-request-origin')).toBe('http://127.0.0.1:3000');
  });
});
