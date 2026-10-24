// T-1627 (22 Oct 12:18:44, live: a proxied read answered 500 while the decisions service restarted). Drives Next's OWN
// rewrite proxy (next/dist/server/lib/router-utils/proxy-request.js, the code that serves /mia-backend/*) against a
// closed port, so it fails on the old app (Next's hard-coded "500 Internal Server Error") and on a Next upgrade that
// changes how the proxy reports an error. No live services; nothing is written.
import {createRequire} from 'node:module';
import http from 'node:http';
import {afterAll, beforeAll, describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const {installProxyUnavailable, isUnreachable, serviceOfPath, RETRY_AFTER_S} = require('../lib/server/backend-unavailable.cjs');
const {proxyRequest} = require('next/dist/server/lib/router-utils/proxy-request.js');
const HttpProxy = require('next/dist/compiled/http-proxy');

const listen = (server) => new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server.address().port)));
const closedPort = async () => { const s = http.createServer(); const port = await listen(s); await new Promise(r => s.close(r)); return port; };
const get = (port, path) => new Promise((resolve, reject) => {
  http.get({host: '127.0.0.1', port, path}, (res) => {
    let text = '';
    res.on('data', (c) => { text += c; });
    res.on('end', () => resolve({status: res.statusCode, headers: res.headers, text}));
  }).on('error', reject);
});

let front; let frontPort; let upPort; let up;
beforeAll(async () => {
  const dead = await closedPort();
  up = http.createServer((req, res) => { res.setHeader('content-type', 'application/json'); res.end('{"ok":true}'); });
  upPort = await listen(up);
  // a stand-in for the web server's router: every path is a rewrite to a service (dead or up), like next.config.js
  front = http.createServer((req, res) => {
    const port = req.url.includes('/up/') ? upPort : dead;
    const url = new URL(`http://127.0.0.1:${port}/api/orchestrator/monitor`);
    proxyRequest(req, res, {protocol: url.protocol, hostname: url.hostname, port: url.port, pathname: url.pathname, query: {}}, undefined, undefined, 5000)
      .catch(() => { /* Next's router logs the rejection; the answer is already written */ });
  });
  frontPort = await listen(front);
});
afterAll(async () => { await new Promise(r => front.close(r)); await new Promise(r => up.close(r)); });

describe('T-1627 the front door when a service is not answering', () => {
  it('next.config.js installs the proxy answer in the server process', () => {
    require('../next.config.js');
    expect(Object.getOwnPropertyDescriptor(HttpProxy.prototype, '__mmUnavailable')?.value).toBe(true);
    expect(installProxyUnavailable(HttpProxy)).toBe(false);   // idempotent: one wrapper, however often the config loads
  });

  it('a proxied read of a stopped service answers 503 + Retry-After with plain words, not 500', async () => {
    installProxyUnavailable(HttpProxy);
    const res = await get(frontPort, '/mia-backend/orchestrator/api/orchestrator/monitor?mode=live');
    expect(res.status).toBe(503);
    expect(res.headers['retry-after']).toBe(String(RETRY_AFTER_S));
    expect(res.headers['content-type']).toMatch(/application\/json/);
    // a 503 is never stored by a cache anyway; `no-store` made Chrome keep an unread body in flight (t1627-unread-error-body)
    expect(res.headers['cache-control']).toBeUndefined();
    expect(JSON.parse(res.text)).toEqual({detail: 'The decisions service is not answering (it may be restarting). Retrying in 5 s.',
      status: 'UNAVAILABLE', service: 'decisions', retry_after_s: 5});
  });

  it('a proxy prefix names its service; a running service is passed through unchanged', async () => {
    // T-1757: the bare same-origin API paths are not proxied any more, so they name no service
    for (const path of ['/api/operations/board', '/api/orchestrator/monitor']) expect(serviceOfPath(path)).toBeNull();
    expect(serviceOfPath('/mia-backend/tracker/api/trades?x=1')).toBe('tracker');
    expect(serviceOfPath('/dashboard')).toBeNull();
    const res = await get(frontPort, '/mia-backend/orchestrator/up/x');
    expect(res.status).toBe(200);
    expect(JSON.parse(res.text)).toEqual({ok: true});
  });

  it("a page's read error says the service is restarting and retrying (lib/get-json shows the answer's detail)", async () => {
    const {readError} = await import('../lib/get-json');
    const {unavailableBody} = require('../lib/server/backend-unavailable.cjs');
    const err = readError(Object.assign(new Error('HTTP 503'), {status: 503, detail: unavailableBody('tracker').detail}));
    expect(err.message).toBe('The trades service is not answering (it may be restarting). Retrying in 5 s.');
    expect(err.status).toBe(503);
    expect(unavailableBody('server').detail).toBe('The MarketMind server is not answering (it may be restarting). Retrying in 5 s.');
  });

  it('only "nobody answered" errors count as unavailable', () => {
    expect(isUnreachable(Object.assign(new Error('x'), {code: 'ECONNREFUSED'}))).toBe(true);
    expect(isUnreachable(Object.assign(new TypeError('fetch failed'), {cause: {code: 'ECONNRESET'}}))).toBe(true);
    expect(isUnreachable(Object.assign(new Error('t'), {name: 'TimeoutError'}))).toBe(true);
    expect(isUnreachable(new SyntaxError('bad JSON'))).toBe(false);
    expect(isUnreachable(null)).toBe(false);
  });
});
