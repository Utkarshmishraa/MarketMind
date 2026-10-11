// T-380: LAN gateway traffic monitor (fake clock), session cap, bind-address rule and the read-only header.
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import http from 'node:http';
import {
  ACCESS_HEADER, bindAddresses, listenPlan, createGateway, createTrafficMonitor, isPrivateBindAddress, pathClass,
} from '../scripts/lan-gateway.mjs';

describe('bind addresses (never 0.0.0.0 or public)', () => {
  it('accepts only RFC 1918', () => {
    for (const ok of ['172.24.80.5', '10.0.0.1', '192.168.1.14']) expect(isPrivateBindAddress(ok)).toBe(true);
    for (const bad of ['0.0.0.0', '8.8.8.8', '127.0.0.2', '169.254.1.1', '100.64.0.1', '172.32.0.1', '::', '', '1.2.3', '192.168.1.300']) {
      expect(isPrivateBindAddress(bad)).toBe(false);
    }
  });
  it('always loopback, extra only when private', () => {
    expect(bindAddresses('')).toEqual(['127.0.0.1']);
    expect(bindAddresses('0.0.0.0')).toEqual(['127.0.0.1']);
    expect(bindAddresses('203.0.113.9')).toEqual(['127.0.0.1']);
    expect(bindAddresses('172.24.80.5')).toEqual(['127.0.0.1', '172.24.80.5']);
    // T-380 mirrored mode: the LAN address listens on :3010 directly; loopback stays :3001; never 0.0.0.0
    expect(listenPlan('192.168.1.14', 3001, '3010')).toEqual([{ address: '127.0.0.1', port: 3001 }, { address: '192.168.1.14', port: 3010 }]);
    expect(listenPlan('192.168.1.14', 3001, '')).toEqual([{ address: '127.0.0.1', port: 3001 }, { address: '192.168.1.14', port: 3001 }]);
    expect(listenPlan('192.168.1.14', 3001, '22')).toEqual([{ address: '127.0.0.1', port: 3001 }, { address: '192.168.1.14', port: 3001 }]);
    expect(listenPlan('0.0.0.0', 3001, '3010')).toEqual([{ address: '127.0.0.1', port: 3001 }]);
  });
});

describe('path classes', () => {
  it('classifies', () => {
    expect(pathClass('/_next/static/a.js')).toBe('static');
    expect(pathClass('/login')).toBe('login');
    expect(pathClass('/api/x?y=1')).toBe('api');
    expect(pathClass('/orchestrator-ui')).toBe('page');
    expect(pathClass('/api/feed', 'text/event-stream')).toBe('events');
  });
});

describe('traffic monitor with a fake clock', () => {
  it('writes one line per minute and warns once above the threshold', () => {
    let t = Date.UTC(2026, 9, 6, 15, 0, 0);
    const lines = [];
    const m = createTrafficMonitor({ now: () => t, log: (l) => lines.push(JSON.parse(l)), alertPerMinute: 3 });
    for (let i = 0; i < 5; i++) m.record({ pathname: '/api/x' });
    const warnings = lines.filter((l) => l.level === 'WARNING');
    expect(warnings).toHaveLength(1);
    expect(warnings[0].event).toBe('mia-lan-gateway-rate-alert');
    expect(warnings[0].threshold).toBe(3);
    t += 61000;
    m.flush();
    const traffic = lines.filter((l) => l.event === 'mia-lan-gateway-traffic');
    expect(traffic).toHaveLength(1);
    expect(traffic[0].total).toBe(5);
    expect(traffic[0].by_class.api).toBe(5);
    t += 61000;
    m.flush();   // an empty minute writes nothing
    expect(lines.filter((l) => l.event === 'mia-lan-gateway-traffic')).toHaveLength(1);
  });

  it('caps distinct sessions and frees them after 15 minutes; never logs the cookie', () => {
    let t = 0;
    const lines = [];
    const m = createTrafficMonitor({ now: () => t, log: (l) => lines.push(l), maxSessions: 2 });
    expect(m.record({ pathname: '/', cookie: 'mia_session=aaa' }).allow).toBe(true);
    expect(m.record({ pathname: '/', cookie: 'mia_session=bbb' }).allow).toBe(true);
    expect(m.record({ pathname: '/', cookie: 'mia_session=aaa' }).allow).toBe(true);
    const third = m.record({ pathname: '/', cookie: 'mia_session=ccc' });
    expect(third.allow).toBe(false);
    expect(third.status).toBe(429);
    expect(m.record({ pathname: '/login' }).allow).toBe(true);   // the login page stays reachable
    t += 16 * 60 * 1000;
    expect(m.record({ pathname: '/', cookie: 'mia_session=ccc' }).allow).toBe(true);
    expect(lines.join('\n')).not.toMatch(/aaa|bbb|ccc/);
  });
});

describe('gateway response header', () => {
  let upstream; let gateway; let port; let marked;
  beforeAll(async () => {
    upstream = http.createServer((req, res) => {
      marked = req.headers['x-mia-lan-gateway'];
      res.writeHead(200, { 'content-type': 'text/plain' }); res.end('ok');
    });
    await new Promise((r) => upstream.listen(0, '127.0.0.1', r));
    gateway = createGateway({ upstreamPort: upstream.address().port });
    await new Promise((r) => gateway.listen(0, '127.0.0.1', r));
    port = gateway.address().port;
  });
  afterAll(() => { gateway.close(); upstream.close(); });
  it('marks remote responses read-only', async () => {
    const res = await fetch(`http://127.0.0.1:${port}/login`);
    expect(res.status).toBe(200);
    expect(res.headers.get(ACCESS_HEADER)).toBe('read-only');
    expect(marked).toBe('1');
  });
  it('answers the Docker health probe without forwarding it to the app', async () => {
    const res = await fetch(`http://127.0.0.1:${port}/_mia/health`);
    expect(res.status).toBe(204);
    expect(res.headers.get(ACCESS_HEADER)).toBe('read-only');
  });
});
