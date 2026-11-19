// T-4238 (owner 19 Nov 2026): the front door of the channel watch. The Chrome extension's ONE write (POST /api/ideas/channel/ingest) passes
// the browser cross-site rule only with a Bearer token and only on that exact path, and still needs the owner (this PC or the owner's
// Tailscale login); the extension's window question and the owner's card reads are owner-only reads. Fixture headers only; no network.
import { afterEach, describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { INGEST_DROP_HEADERS, isChannelIngest } from '../lib/channel-ingest.js';
import { PEER_HEADER, PEER_LOCAL, PEER_OTHER } from '../lib/peer-trust.mjs';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const INGEST = '/api/ideas/channel/ingest';
const TOKEN = 'Bearer 0123456789abcdef0123456789abcdef';
const EXTENSION = { origin: 'chrome-extension://abcdefghijklmnopabcdefghijklmnop', 'sec-fetch-site': 'cross-site' };

const call = (pathname, { method = 'POST', host = '127.0.0.1:4000', peer = PEER_LOCAL, login, headers = {} } = {}) => {
  const scheme = host.endsWith('.ts.net') ? 'https' : 'http';
  const h = new Headers({ host, 'content-type': 'application/json', ...headers });
  if (peer) h.set(PEER_HEADER, peer);
  if (login) h.set('tailscale-user-login', login);
  return new NextRequest(new URL(pathname, `${scheme}://${host}`), { method, headers: h, body: method === 'GET' ? undefined : '{"post_id":"1"}' });
};

afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; });

describe('T-4238 the extension\'s ingest write', () => {
  it('is recognised only as POST on the exact path with a Bearer token', () => {
    expect(isChannelIngest('POST', INGEST, TOKEN)).toBe(true);
    expect(isChannelIngest('POST', '/api/ideas/channel/%69ngest', TOKEN)).toBe(true);        // a percent-encoded spelling is the same path
    expect(isChannelIngest('GET', INGEST, TOKEN)).toBe(false);
    expect(isChannelIngest('POST', INGEST, '')).toBe(false);
    expect(isChannelIngest('POST', INGEST, 'Bearer short')).toBe(false);
    expect(isChannelIngest('POST', INGEST, 'Basic 0123456789abcdef0123456789abcdef')).toBe(false);
    expect(isChannelIngest('POST', '/api/ideas/channel/ingest/x', TOKEN)).toBe(false);
    expect(isChannelIngest('POST', '/api/ideas/other', TOKEN)).toBe(false);
  });

  it('passes from the extension\'s origin on this PC, reaches the write proxy and loses its browser-origin headers', async () => {
    const response = await middleware(call(INGEST, { headers: { authorization: TOKEN, ...EXTENSION } }));
    expect(response.status).toBe(200);
    expect(new URL(response.headers.get('x-middleware-rewrite')).pathname).toBe('/api/service-write/ideas/channel/ingest');
    const kept = String(response.headers.get('x-middleware-override-headers') || '').split(',');
    for (const name of INGEST_DROP_HEADERS) expect(kept, name).not.toContain(name);
    expect(kept).toContain('authorization');                                                  // the channel token goes on to the ideas service
  });

  it('passes for the owner\'s Tailscale login too', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    const response = await middleware(call(INGEST, { host: TS, login: OWNER, headers: { authorization: TOKEN, ...EXTENSION } }));
    expect(response.status).toBe(200);
  });

  it('is refused from a foreign origin without the Bearer token and on any other path', async () => {
    for (const path of [INGEST, '/api/ideas/channel/other', '/api/ideas/ask']) {
      const response = await middleware(call(path, { headers: EXTENSION }));
      expect(response.status, path).toBe(403);
    }
    const other = await middleware(call('/api/ideas/ask', { headers: { authorization: TOKEN, ...EXTENSION } }));
    expect(other.status).toBe(403);                                                           // the token opens this one path only
  });

  it('is still owner-only: a backend container, a tailnet visitor with no login and a tester get 403', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const who of [{ peer: PEER_OTHER }, { peer: null }, { host: TS }, { host: TS, login: 'friend@example.com' }]) {
      const response = await middleware(call(INGEST, { ...who, headers: { authorization: TOKEN, ...EXTENSION } }));
      expect(response.status, JSON.stringify(who)).toBe(403);
    }
  });
});

describe('T-4238 the channel reads are owner-only', () => {
  const reads = ['/api/ideas/channel-ideas', '/api/ideas/channel-ideas?day=2026-11-19', '/api/ideas/channel-report', '/api/ideas/channel/window'];

  it('a viewer gets the private-read 403 and the owner passes', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of reads) {
      const viewer = await middleware(call(path, { method: 'GET', host: TS }));
      expect(viewer.status, path).toBe(403);
      expect((await viewer.json()).private, path).toBe(true);
      const owner = await middleware(call(path, { method: 'GET' }));
      expect(owner.status, path).toBe(200);
    }
  });
});
