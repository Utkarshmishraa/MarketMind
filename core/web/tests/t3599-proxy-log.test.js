// T-3599 (owner log 14 Nov 2026 14:59, 15:00, 15:18, each an ideas start): every refused proxied call logged a ten-line
// error object twice (Next's proxy-request.js "Failed to proxy <target>" + the router's console.error of the same
// rejection). Drives Next's OWN rewrite proxy against a closed port, like t1627: one plain counted line per call
// (route, peer, 'starting'), none of Next's two error blocks; other console.error calls are untouched. Fails on the old
// code (two console.error calls per refused call, no proxyUnavailableLine). No live services; nothing is written.
import {createRequire} from 'node:module';
import http from 'node:http';
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';

const require = createRequire(import.meta.url);
const {installProxyUnavailable, installProxyLogFilter, proxyUnavailableLine, OUTAGE_GAP_MS} = require('../lib/server/backend-unavailable.cjs');
const {proxyRequest} = require('next/dist/server/lib/router-utils/proxy-request.js');
const HttpProxy = require('next/dist/compiled/http-proxy');

const listen = (server) => new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server.address().port)));
const closedPort = async () => { const s = http.createServer(); const port = await listen(s); await new Promise(r => s.close(r)); return port; };
const get = (port, path) => new Promise((resolve, reject) => {
  http.get({host: '127.0.0.1', port, path}, (res) => {
    res.resume();
    res.on('end', () => resolve(res.statusCode));
  }).on('error', reject);
});

let front; let frontPort; let dead;
beforeAll(async () => {
  installProxyUnavailable(HttpProxy);
  dead = await closedPort();
  front = http.createServer((req, res) => {
    const url = new URL(`http://127.0.0.1:${dead}/api/ideas/monitor`);
    proxyRequest(req, res, {protocol: url.protocol, hostname: url.hostname, port: url.port, pathname: url.pathname, query: {}}, undefined, undefined, 5000)
      .catch((err) => console.error(err));   // what Next's router-server does with the rejection
  });
  frontPort = await listen(front);
});
afterAll(async () => { await new Promise(r => front.close(r)); });

describe('T-3599 a refused proxied call is one plain line', () => {
  it('logs one counted line (route, peer, starting) and none of Next\'s error blocks', async () => {
    const before = console.error;
    const errors = vi.fn();
    console.error = errors;
    installProxyLogFilter();   // the filter the server installs, here over the recording stand-in
    const warns = vi.spyOn(console, 'warn').mockImplementation(() => {});
    try {
      for (let i = 0; i < 3; i += 1) expect(await get(frontPort, '/api/ideas/monitor?mode=live&secret=x')).toBe(503);
      await new Promise((r) => setTimeout(r, 20));   // the router's catch runs after the answer
      expect(errors).not.toHaveBeenCalled();   // old: 2 per call ('Failed to proxy ...' + the error object)
      const lines = warns.mock.calls.map((c) => String(c[0])).filter((l) => l.startsWith('web proxy:'));
      expect(lines).toHaveLength(3);
      expect(lines[0]).toMatch(new RegExp(`^web proxy: ideas starting \\(ECONNREFUSED\\) GET /api/ideas/monitor -> 127\\.0\\.0\\.1:${dead}; refused call 1 since `));
      expect(lines[2]).toContain('refused call 3 since');
      expect(lines.every((l) => !l.includes('\n') && !l.includes('secret'))).toBe(true);   // one line, no query
      console.error('another error');   // everything else still reaches console.error
      expect(errors).toHaveBeenCalledWith('another error');
    } finally {
      console.error = before;
      warns.mockRestore();
    }
  });

  it('a new outage starts a new count', () => {
    const err = Object.assign(new Error('connect ECONNREFUSED'), {code: 'ECONNREFUSED'});
    const req = {url: '/api/trades/positions?x=1', method: 'GET'};
    const log = () => {};
    const t0 = 1_800_000_000_000;
    expect(proxyUnavailableLine(err, req, 'http://trades:8002/', {now: t0, log})).toContain('refused call 1');
    expect(proxyUnavailableLine(err, req, 'http://trades:8002/', {now: t0 + 1000, log})).toContain('refused call 2');
    const later = proxyUnavailableLine(err, req, 'http://trades:8002/', {now: t0 + 1000 + OUTAGE_GAP_MS + 1, log});
    expect(later).toMatch(/^web proxy: trades starting \(ECONNREFUSED\) GET \/api\/trades\/positions -> trades:8002; refused call 1 since /);
    const reset = Object.assign(new Error('socket hang up'), {code: 'ECONNRESET'});
    expect(proxyUnavailableLine(reset, req, 'http://trades:8002/', {now: t0, log})).toContain('trades not answering (ECONNRESET)');
  });
});
