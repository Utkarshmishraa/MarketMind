import { describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { hostRefusal, LOOPBACK_WRITE_HEADER } from '../lib/host-guard.mjs';
import { OWNER_READ_HEADER } from '../lib/owner-private.mjs';
import { createWriteProxyService } from '../lib/server/service-write/write-proxy-service.server.js';

const request = (pathname, {method = 'GET', host = 'localhost:3000', origin, site = 'same-origin'} = {}) => {
  const headers = new Headers({host, 'sec-fetch-site': site, 'x-marketmind-peer': 'local'});   // T-3512: the web server's stamp for a connection from this PC
  if (origin) headers.set('origin', origin);
  return new NextRequest(new URL(pathname, `http://${host}`), {method, headers});
};

describe('app access through localhost and private Tailscale Serve', () => {
  it('allows same-origin writes from this PC (live :4000, local :3000) and sends them to the token proxy', async () => {
    for (const host of ['127.0.0.1:4000', 'localhost:3000']) {
      const response = await middleware(request('/api/ideas/inbox/1/approve', {
        method: 'POST', host, origin: `http://${host}`,
      }));
      expect(response.status).toBe(200);
      expect(new URL(response.headers.get('x-middleware-rewrite')).pathname).toBe('/api/service-write/ideas/inbox/1/approve');
    }
  });

  // T-1768: only the PC itself writes; the tailnet host (the phone) is view only
  it.each([
    ['POST', '/api/ideas/inbox/1/approve'],
    ['POST', '/api/trades/personal-trades/1/close'],
    ['DELETE', '/api/broker/kite/session'],
    ['PATCH', '/api/ideas/alerts/ack'],
    ['POST', '/api/service-write/ideas/inbox/1/approve'],
  ])('refuses %s %s from the Tailscale host with a clear view-only answer', async (method, path) => {
    const response = await middleware(request(path, {method, host: 'utkarsh-1.tailfa041a.ts.net', origin: 'https://utkarsh-1.tailfa041a.ts.net'}));
    expect(response.status).toBe(403);
    expect(await response.json()).toEqual({detail: 'View only from this device'});
  });

  it('lets the owner write through the Tailscale link (Serve adds the signed-in login; owner 25 Oct)', async () => {
    const host = 'utkarsh-1.tailfa041a.ts.net';
    const req = request('/api/ideas/inbox/1/approve', {method: 'POST', host, origin: `https://${host}`});
    req.headers.set('tailscale-user-login', 'owner@example.com');
    // committee review 13 Nov (action 14): the owner list fails closed, so the owner is the login it names
    process.env.MIA_OWNER_TAILSCALE_LOGINS = 'owner@example.com';
    try {
      expect((await middleware(req)).status).not.toBe(403);
    } finally {
      delete process.env.MIA_OWNER_TAILSCALE_LOGINS;
    }
  });

  it('refuses a loopback Host that came through Tailscale Serve', async () => {
    const req = request('/api/ideas/inbox/1/approve', {method: 'POST', host: '127.0.0.1:4000', origin: 'http://127.0.0.1:4000'});
    req.headers.set('tailscale-user-login', 'owner@example.com');
    expect((await middleware(req)).status).toBe(403);
  });

  it('lets the phone read ops and ideas and ask the library; asking about an idea stays with the owner (owner 16 Nov 2026)', async () => {
    const host = 'utkarsh-1.tailfa041a.ts.net';
    expect((await middleware(request('/api/ideas/operations/board', {host}))).status).toBe(200);
    expect((await middleware(request('/api/ideas/inbox', {host}))).status).toBe(200);   // the T-3383 owner-only rule is deleted
    for (const path of ['/api/broker/knowledge/ask', '/api/broker/kite/complete']) {
      expect((await middleware(request(path, {method: 'POST', host, origin: `https://${host}`}))).status).toBe(200);
    }
    for (const path of ['/api/ideas/desk/ai/ask', '/api/ideas/ask', '/api/ideas/ask/stream']) {
      expect((await middleware(request(path, {method: 'POST', host, origin: `https://${host}`}))).status, path).toBe(403);
    }
  });

  it('strips a browser-supplied loopback marker on every path', async () => {
    for (const path of ['/api/ideas/inbox/1/approve', '/api/service-write/ideas/x']) {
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
      await service.forward('ideas', 'api/ideas/inbox/1/approve', '', 'POST', new Headers({'x-marketmind-peer': 'local', ...headers}), new ArrayBuffer(0));
      return upstream.mock.calls[0][1].headers.get(LOOPBACK_WRITE_HEADER);
    };
    expect(await forwarded({host: '127.0.0.1:4000'})).toBe('1');
    expect(await forwarded({host: 'utkarsh-1.tailfa041a.ts.net', [LOOPBACK_WRITE_HEADER]: '1'})).toBeNull();
    expect(await forwarded({host: 'localhost:3000', 'tailscale-user-login': 'owner@example.com'})).toBeNull();
  });

  // T-3045: Ask's facts carry the owner's position only with this mark; a viewer never gets it
  it('marks a proxied read as the owner\'s only for the owner and removes a browser copy everywhere', async () => {
    const mark = (response) => response.headers.get(`x-middleware-request-${OWNER_READ_HEADER}`);
    const read = (host, login, forged) => {
      const req = request('/api/ideas/ask/evidence?symbol=SIMSTOCK26NOV77CE', {host});
      if (login) req.headers.set('tailscale-user-login', login);
      if (forged) req.headers.set(OWNER_READ_HEADER, '1');
      return middleware(req);
    };
    expect(mark(await read('127.0.0.1:4000'))).toBe('1');
    expect(mark(await read('utkarsh-1.tailfa041a.ts.net', null, true))).toBeNull();   // the viewer's forged copy
    expect(mark(await read('127.0.0.1:4000', 'owner@example.com', true))).toBeNull();
    const direct = request('/api/service-write/ideas/ask', {method: 'POST', host: 'utkarsh-1.tailfa041a.ts.net', origin: 'https://utkarsh-1.tailfa041a.ts.net'});
    direct.headers.set(OWNER_READ_HEADER, '1');
    expect(mark(await middleware(direct))).toBeNull();
  });

  it('the write proxy marks an ask as the owner\'s only for the owner, never trusting a browser copy', async () => {
    const forwarded = async (headers) => {
      const upstream = vi.fn().mockResolvedValue(new Response('{}', {status: 200}));
      const service = createWriteProxyService({backendUrl: () => 'http://ideas:8001', request: upstream, tokenHeaders: () => ({})});
      await service.forward('ideas', 'api/ideas/ask', '', 'POST', new Headers({'x-marketmind-peer': 'local', ...headers}), new ArrayBuffer(0));
      return upstream.mock.calls[0][1].headers.get(OWNER_READ_HEADER);
    };
    expect(await forwarded({host: '127.0.0.1:4000'})).toBe('1');
    expect(await forwarded({host: 'utkarsh-1.tailfa041a.ts.net', [OWNER_READ_HEADER]: '1'})).toBeNull();
    expect(await forwarded({host: 'localhost:3000', 'tailscale-user-login': 'owner@example.com', [OWNER_READ_HEADER]: '1'})).toBeNull();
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
    const response = await middleware(request('/api/ideas/session/mode', {
      host: 'laptop.ts.net', origin: 'https://laptop.ts.net',
    }));
    expect(response.headers.get('x-middleware-override-headers')).toContain('origin');
    expect(response.headers.get('x-middleware-request-origin')).toBe('http://127.0.0.1:3000');
  });
});
