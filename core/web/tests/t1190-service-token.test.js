// T-1190: the Next.js server attaches the service token to browser writes it forwards; the browser never sees it.
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { serviceWritePath } from '../lib/service-write-routes.js';
import { SERVICE_TOKEN_HEADER, readServiceToken, serviceTokenHeaders } from '../lib/server/service-token.server.js';
import { createWriteProxyService } from '../lib/server/service-write/write-proxy-service.server.js';
import { writeTarget, writeProxyController } from '../lib/server/service-write/write-proxy-controller.js';
import { createBrokerService } from '../lib/server/broker/broker-service.server.js';

const tokenFile = (value) => {
  const path = join(mkdtempSync(join(tmpdir(), 'mm-t1190-')), 'service-token');
  writeFileSync(path, value);
  return path;
};

const request = (pathname, { method = 'GET', headers = {} } = {}) => new NextRequest(
  new URL(pathname, 'http://localhost:3000'),
  { method, headers: new Headers({ host: 'localhost:3000', 'sec-fetch-site': 'same-origin', ...headers }) });

const BACKENDS = { orchestrator: 'http://decisions:8001', tracker: 'http://trades:8002', server: 'http://server:8000' };

describe('service token file (server side only)', () => {
  it('reads and trims the token; unset or missing file means no header (the backend then refuses)', () => {
    const path = tokenFile('abc123\n');
    expect(readServiceToken({ MARKETMIND_SERVICE_TOKEN_FILE: path })).toBe('abc123');
    expect(serviceTokenHeaders({ MARKETMIND_SERVICE_TOKEN_FILE: path })).toEqual({ [SERVICE_TOKEN_HEADER]: 'abc123' });
    expect(serviceTokenHeaders({})).toEqual({});
    expect(serviceTokenHeaders({ MARKETMIND_SERVICE_TOKEN_FILE: join(tmpdir(), 'mm-no-such-token') })).toEqual({});
  });
});

describe('browser writes are routed to the token-attaching proxy', () => {
  it('maps every proxied backend write and leaves reads alone', () => {
    expect(serviceWritePath('POST', '/mia-backend/orchestrator/api/orchestrator/ban-list')).toBe('/api/service-write/orchestrator/api/orchestrator/ban-list');
    expect(serviceWritePath('PATCH', '/mia-backend/tracker/api/tracker/personal/positions/7')).toBe('/api/service-write/tracker/api/tracker/personal/positions/7');
    expect(serviceWritePath('DELETE', '/mia-backend/server/zerodha/holdings/manual')).toBe('/api/service-write/server/zerodha/holdings/manual');
    expect(serviceWritePath('POST', '/mia-backend/orchestrator/api/orchestrator/inbox/1/approve')).toBe('/api/service-write/orchestrator/api/orchestrator/inbox/1/approve');
    expect(serviceWritePath('POST', '/mia-backend/orchestrator/api/operations/events')).toBe('/api/service-write/orchestrator/api/operations/events');
    // T-1757: the bare same-origin API paths are no longer proxied, so they are not service writes either
    expect(serviceWritePath('POST', '/api/orchestrator/inbox/1/approve')).toBeNull();
    expect(serviceWritePath('POST', '/api/operations/events')).toBeNull();
    expect(serviceWritePath('GET', '/mia-backend/orchestrator/api/orchestrator/status')).toBeNull();
    expect(serviceWritePath('POST', '/api/shell/machine')).toBeNull();
    expect(serviceWritePath('POST', '/api/broker/kite/credentials')).toBeNull();
  });

  it.each([
    ['/mia-backend/server/ai/model/warm', '/api/service-write/server/ai/model/warm'],
    ['/mia-backend/orchestrator/api/orchestrator/alerts/a1/ack', '/api/service-write/orchestrator/api/orchestrator/alerts/a1/ack'],
    ['/mia-backend/tracker/api/trades', '/api/service-write/tracker/api/trades'],
    ['/mia-backend/orchestrator/api/orchestrator/refresh', '/api/service-write/orchestrator/api/orchestrator/refresh'],
  ])('T-1273 routes the browser write %s through the service proxy', (path, expected) => {
    expect(serviceWritePath('POST', path)).toBe(expected);
  });

  it('middleware rewrites a same-origin desk write to the Node proxy and strips a browser-sent token', async () => {
    const response = await middleware(request('/mia-backend/orchestrator/api/orchestrator/inbox/1/approve', {
      method: 'POST', headers: { origin: 'http://localhost:3000', [SERVICE_TOKEN_HEADER]: 'forged' },
    }));
    expect(response.headers.get('x-middleware-rewrite')).toBe('http://localhost:3000/api/service-write/orchestrator/api/orchestrator/inbox/1/approve');
    expect(response.headers.get('x-middleware-override-headers')).not.toContain('x-marketmind-service-token');
    const read = await middleware(request('/mia-backend/orchestrator/api/orchestrator/status'));
    expect(read.headers.get('x-middleware-rewrite')).toBeNull();
    expect(read.headers.get('x-middleware-next')).toBe('1');
  });

  it('still refuses a cross-site write before any rewrite', async () => {
    const response = await middleware(request('/mia-backend/orchestrator/api/orchestrator/ban-list', {
      method: 'POST', headers: { origin: 'https://evil.example', 'sec-fetch-site': 'cross-site' },
    }));
    expect(response.status).toBe(403);
  });
});

describe('the Node proxy attaches the token server-side', () => {
  it('forwards method, path, query and body with the server token, never the browser one', async () => {
    const upstream = vi.fn().mockResolvedValue(new Response('{"status":"accepted"}', { status: 202, headers: { 'content-type': 'application/json' } }));
    const service = createWriteProxyService({
      backendUrl: (name) => BACKENDS[name],
      request: upstream,
      tokenHeaders: () => serviceTokenHeaders({ MARKETMIND_SERVICE_TOKEN_FILE: tokenFile('srv-token') }),
    });
    const body = new TextEncoder().encode('{"symbols":[]}');
    const reply = await service.forward('orchestrator', 'api/orchestrator/ban-list', '?x=1', 'POST',
      new Headers({ 'content-type': 'application/json', [SERVICE_TOKEN_HEADER]: 'forged', host: 'localhost:3000' }), body.buffer);
    expect(reply.status).toBe(202);
    expect(await reply.json()).toEqual({ status: 'accepted' });
    const [url, init] = upstream.mock.calls[0];
    expect(url).toBe('http://decisions:8001/api/orchestrator/ban-list?x=1');
    expect(init.method).toBe('POST');
    expect(init.headers.get(SERVICE_TOKEN_HEADER)).toBe('srv-token');
    expect(init.headers.get('host')).toBeNull();
    expect(init.headers.get('content-type')).toBe('application/json');
    expect(new TextDecoder().decode(init.body)).toBe('{"symbols":[]}');
  });

  it('refuses an unknown backend and splits the route path', async () => {
    const upstream = vi.fn();
    const service = createWriteProxyService({ request: upstream, tokenHeaders: () => ({}) });
    expect((await service.forward('ai', 'v1/apply', '', 'POST', new Headers(), new ArrayBuffer(0))).status).toBe(404);
    expect(upstream).not.toHaveBeenCalled();
    expect(writeTarget({ backend: 'tracker', path: ['api', 'trades'] })).toEqual({ backend: 'tracker', path: 'api/trades' });
  });

  it('T-1273: after the middleware rewrite the target comes from the route params, not the browser path', async () => {
    // live 22 Oct: nextUrl.pathname is still /mia-backend/server/... here; reading it gave 404 'Not found' on every write
    const forward = vi.fn().mockResolvedValue(new Response(null, { status: 202 }));
    const reply = await writeProxyController.forward(request('/mia-backend/server/ai/model/warm', { method: 'POST' }),
      { params: { backend: 'server', path: ['ai', 'model', 'warm'] } }, { forward });
    expect(reply.status).toBe(202);
    expect(forward.mock.calls[0].slice(0, 2)).toEqual(['server', 'ai/model/warm']);
  });

  const failedWrite = (error) => writeProxyController.forward(request('/api/service-write/tracker/api/trades', { method: 'POST' }),
    { params: { backend: 'tracker', path: ['api', 'trades'] } }, { forward: () => Promise.reject(error) });
  const fetchFailed = (code) => Object.assign(new TypeError('fetch failed'), { cause: Object.assign(new Error(code), { code }) });

  it.each(['ECONNREFUSED', 'ENOTFOUND'])('a write whose connection was never made (%s) answers 503 "not sent" (T-1627)', async (code) => {
    const reply = await failedWrite(fetchFailed(code));
    expect(reply.status).toBe(503);
    expect(reply.headers.get('retry-after')).toBe('5');
    const body = await reply.json();
    expect(body.status).toBe('NOT_SENT');
    expect(body.detail).toMatch(/^The trades service is not answering .*Your change was not sent/);
    expect(body.detail).not.toMatch(/Retrying/);
  });

  it('review 24 Oct: a write that timed out has an unknown outcome: 504, no Retry-After, check before trying again', async () => {
    const reply = await failedWrite(new DOMException('The operation was aborted due to timeout', 'TimeoutError'));
    expect(reply.status).toBe(504);
    expect(reply.headers.get('retry-after')).toBeNull();
    const body = await reply.json();
    expect(body.status).toBe('OUTCOME_UNKNOWN');
    expect(body.detail).toMatch(/did not answer in time.*may or may not have been applied: check the item before trying again/);
    expect(body.detail).not.toMatch(/Retrying|not sent/);
  });

  it.each([['ECONNRESET', fetchFailed('ECONNRESET')], ['UND_ERR_SOCKET', fetchFailed('UND_ERR_SOCKET')], ['no code', new Error('down')]])(
    'review 24 Oct: a write that failed after the request left (%s) answers 502 outcome unknown', async (_name, error) => {
      const reply = await failedWrite(error);
      expect(reply.status).toBe(502);
      expect(reply.headers.get('retry-after')).toBeNull();
      const body = await reply.json();
      expect(body.status).toBe('OUTCOME_UNKNOWN');
      expect(body.detail).toMatch(/^The trades service dropped the connection before answering\. .*check the item before trying again/);
    });

  it('the broker credentials save carries the token too', async () => {
    const upstream = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) });
    const service = createBrokerService({ backendUrl: () => 'http://server:8000', request: upstream,
      tokenHeaders: () => ({ [SERVICE_TOKEN_HEADER]: 'srv-token' }) });
    await service.saveKiteCredentials({ api_key: 'k', api_secret: 's' });
    expect(upstream.mock.calls[0][1].headers[SERVICE_TOKEN_HEADER]).toBe('srv-token');
  });
});
