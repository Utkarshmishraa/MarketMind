// T-3512 (P0 security): the owner is decided from the connection the web server saw, never from the Host header alone.
// A backend container sending `Host: localhost` to web:3000 (arrives on web's backend address) is a viewer and its owner
// writes are refused; the genuine published-port / loopback path stays the owner; Tailscale logins are unchanged.
import http from 'node:http';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { accessRole, trustedWriter, LOOPBACK_WRITE_HEADER } from '../lib/host-guard.mjs';
import {
  PEER_HEADER, PEER_LOCAL, PEER_OTHER, createPeerStamp, defaultRouteInterfaces, ingressAddresses, normalizeAddress, peerIsLocal,
} from '../lib/peer-trust.mjs';
import { createWriteProxyService } from '../lib/server/service-write/write-proxy-service.server.js';

// The web container as compose.yaml builds it: eth0 on the backend network (internal, no default route), eth1 on
// host-ingress (the published port's network, the default route).
const ROUTES = [
  'Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT',
  'eth1\t00000000\t010014AC\t0003\t0\t0\t0\t00000000\t0\t0\t0',
  'eth0\t000013AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0',
  'eth1\t000014AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0',
].join('\n');
const INTERFACES = {
  lo: [{ address: '127.0.0.1', family: 'IPv4', internal: true }],
  eth0: [{ address: '172.19.0.7', family: 'IPv4', internal: false }],   // backend: what ideas / ai reach as web:3000
  eth1: [{ address: '172.20.0.3', family: 'IPv4', internal: false }],   // host-ingress: Docker's port forward 4000 -> 3000
};
const BACKEND_ADDRESS = '172.19.0.7';
const INGRESS_ADDRESS = '172.20.0.3';

const nodeRequest = (localAddress, headers = {}) => {
  const raw = Object.entries(headers).flat();
  return { socket: { localAddress }, headers: Object.fromEntries(Object.entries(headers).map(([k, v]) => [k.toLowerCase(), v])), rawHeaders: raw };
};
const stampFor = (overrides = {}) => createPeerStamp({ networkInterfaces: () => INTERFACES, readRoutes: () => ROUTES, ...overrides });

const nextRequest = (pathname, { method = 'GET', host = 'localhost:3000', peer, login } = {}) => {
  const headers = new Headers({ host, 'sec-fetch-site': 'same-origin', origin: `http://${host}` });
  if (peer) headers.set(PEER_HEADER, peer);
  if (login) headers.set('tailscale-user-login', login);
  return new NextRequest(new URL(pathname, `http://${host}`), { method, headers });
};

afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; });

describe('the connection stamp (lib/peer-trust.mjs)', () => {
  it('finds the default-route interface and its addresses only', () => {
    expect([...defaultRouteInterfaces(ROUTES)]).toEqual(['eth1']);
    expect([...ingressAddresses(INTERFACES, ROUTES)]).toEqual([INGRESS_ADDRESS]);
    expect(normalizeAddress('::ffff:172.20.0.3')).toBe(INGRESS_ADDRESS);
  });

  it('stamps a backend-network connection "other" even when it forged the stamp and a loopback Host', () => {
    const req = nodeRequest(BACKEND_ADDRESS, { Host: 'localhost', 'X-MarketMind-Peer': 'local' });
    expect(stampFor()(req)).toBe(PEER_OTHER);
    expect(req.headers[PEER_HEADER]).toBe(PEER_OTHER);
    expect(req.rawHeaders.filter((v, i) => i % 2 === 0 && v.toLowerCase() === PEER_HEADER)).toHaveLength(1);
    expect(req.rawHeaders.at(-1)).toBe(PEER_OTHER);
  });

  it('stamps the published-port network and loopback "local"', () => {
    expect(stampFor()(nodeRequest(INGRESS_ADDRESS, { Host: '127.0.0.1:4000' }))).toBe(PEER_LOCAL);
    expect(stampFor()(nodeRequest(`::ffff:${INGRESS_ADDRESS}`))).toBe(PEER_LOCAL);
    expect(stampFor()(nodeRequest('127.0.0.1'))).toBe(PEER_LOCAL);
    expect(stampFor()(nodeRequest('::1'))).toBe(PEER_LOCAL);
  });

  it('fails closed: no route table means only loopback is local', () => {
    const stamp = stampFor({ readRoutes: () => { throw new Error('ENOENT'); } });
    expect(stamp(nodeRequest(INGRESS_ADDRESS))).toBe(PEER_OTHER);
    expect(stamp(nodeRequest('127.0.0.1'))).toBe(PEER_LOCAL);
    expect(peerIsLocal(undefined, new Set([INGRESS_ADDRESS]))).toBe(false);
  });

  it('re-reads the network after 30 s, not on every request', () => {
    let reads = 0; let at = 0;
    const stamp = stampFor({ readRoutes: () => { reads += 1; return ROUTES; }, now: () => at });
    stamp(nodeRequest(INGRESS_ADDRESS)); at = 29_999; stamp(nodeRequest(INGRESS_ADDRESS));
    expect(reads).toBe(1);
    at = 30_000; stamp(nodeRequest(INGRESS_ADDRESS));
    expect(reads).toBe(2);
  });

  it('a real server overwrites a client copy of the stamp before anything reads it', async () => {
    const stamp = createPeerStamp({ networkInterfaces: () => ({}), readRoutes: () => '' });
    const seen = [];
    const server = http.createServer((req, res) => { stamp(req); seen.push(req.headers[PEER_HEADER]); res.end('ok'); });
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    try {
      const { port } = server.address();
      await fetch(`http://127.0.0.1:${port}/`, { headers: { [PEER_HEADER]: 'forged' } });
    } finally {
      await new Promise(resolve => server.close(resolve));
    }
    expect(seen).toEqual([PEER_LOCAL]);   // a loopback connection; the forged value never survives
  });
});

describe('accessRole needs the stamp (lib/host-guard.mjs)', () => {
  const headers = (host, peer, login) => {
    const h = new Headers({ host });
    if (peer) h.set(PEER_HEADER, peer);
    if (login) h.set('tailscale-user-login', login);
    return h;
  };

  it('a forged loopback Host from a backend container is a viewer, not the owner', () => {
    for (const host of ['localhost', 'localhost:3000', '127.0.0.1:4000', '[::1]:3000']) {
      expect(accessRole(headers(host))).toBe('viewer');                  // no stamp (e.g. a server without it)
      expect(accessRole(headers(host, PEER_OTHER))).toBe('viewer');      // stamped from the backend network
      expect(trustedWriter(headers(host, PEER_OTHER))).toBe(false);
    }
  });

  it('the genuine local path is still the owner', () => {
    expect(accessRole(headers('127.0.0.1:4000', PEER_LOCAL))).toBe('owner');
    expect(accessRole(headers('localhost:3000', PEER_LOCAL))).toBe('owner');
  });

  it('Tailscale logins are unchanged on the published port, and a forged login from a container is a viewer', () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = 'owner@example.com';
    const ts = 'utkarsh-1.tailfa041a.ts.net';
    expect(accessRole(headers(ts, PEER_LOCAL, 'owner@example.com'))).toBe('owner');
    expect(accessRole(headers(ts, PEER_LOCAL, 'friend@example.com'))).toBe('tester');
    expect(accessRole(headers(ts, PEER_LOCAL))).toBe('viewer');
    expect(accessRole(headers('127.0.0.1:4000', PEER_LOCAL, 'owner@example.com'))).toBe('viewer');
    expect(accessRole(headers(ts, PEER_OTHER, 'owner@example.com'))).toBe('viewer');
  });
});

describe('middleware and the write proxy', () => {
  it('refuses an owner write with a forged loopback Host from another container (403)', async () => {
    for (const peer of [undefined, PEER_OTHER]) {
      const response = await middleware(nextRequest('/api/ideas/inbox/1/approve', { method: 'POST', host: 'localhost:3000', peer }));
      expect(response.status).toBe(403);
      expect(await response.json()).toEqual({ detail: 'View only from this device' });
    }
  });

  it('lets the genuine owner write through to the token proxy', async () => {
    const response = await middleware(nextRequest('/api/ideas/inbox/1/approve', { method: 'POST', host: '127.0.0.1:4000', peer: PEER_LOCAL }));
    expect(response.status).toBe(200);
    expect(new URL(response.headers.get('x-middleware-rewrite')).pathname).toBe('/api/service-write/ideas/inbox/1/approve');
  });

  it('refuses a backend container the owner private reads, like any viewer', async () => {
    const response = await middleware(nextRequest('/api/trades/personal/positions', { host: 'localhost:3000', peer: PEER_OTHER }));
    expect(response.status).toBe(403);
  });

  it('the write proxy marks no loopback write without the stamp and never forwards the stamp', async () => {
    const sent = [];
    const proxy = createWriteProxyService({
      backendUrl: () => 'http://ideas:8001', tokenHeaders: () => ({}),
      request: async (url, init) => { sent.push(init.headers); return new Response('{}', { status: 200 }); },
    });
    await proxy.forward('ideas', 'inbox/1/approve', '', 'POST', new Headers({ host: 'localhost:3000', [PEER_HEADER]: PEER_OTHER }), null);
    await proxy.forward('ideas', 'inbox/1/approve', '', 'POST', new Headers({ host: 'localhost:3000', [PEER_HEADER]: PEER_LOCAL }), null);
    expect(sent[0].has(LOOPBACK_WRITE_HEADER)).toBe(false);
    expect(sent[1].get(LOOPBACK_WRITE_HEADER)).toBe('1');
    expect(sent.every(h => !h.has(PEER_HEADER))).toBe(true);
  });
});

// The stamp exists only when server.mjs serves the app: a plain `next start` sets none, so no one is the owner there
// (fails closed) but a forged stamp would pass. Every place that serves the build therefore runs server.mjs.
describe('every web server runs server.mjs, never next start', () => {
  const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
  const read = (...parts) => readFileSync(path.join(ROOT, ...parts), 'utf8');

  it('the Docker image starts server.mjs', () => {
    const compose = read('deploy', 'docker', 'compose.yaml');
    const web = compose.slice(compose.indexOf('\n  web:'), compose.indexOf('\n  broker:'));
    expect(web).toContain('CMD ["node", "server.mjs", "--hostname", "0.0.0.0", "--port", "3000"]');
    expect(web).not.toMatch(/next\/dist\/bin\/next", "start"/);
  });

  it.each([['client-e2e.sh'], ['collaboration-targeted-playwright.sh']])('scripts/%s serves the test build with server.mjs', (file) => {
    const body = read('scripts', file);
    expect(body).toMatch(/node server\.mjs -p "\$\w+" -H 127\.0\.0\.1/);
    expect(body).not.toMatch(/\.bin\/next start/);
  });

  it('server.mjs stamps every request and upgrade before Next sees it', () => {
    const body = read('core', 'web', 'server.mjs');
    expect(body).toMatch(/createServer\(\(req, res\) => \{\s*stamp\(req\);\s*handle\(req, res\)/);
    expect(body).toMatch(/server\.on\('upgrade', \(req, socket, head\) => \{\s*stamp\(req\);/);
  });
});
