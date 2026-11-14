// T-3548 (Systems & Backtest review, 14 Nov 2026): direct regression tests that the two owner actions the review named,
// Test a day's submit (POST /api/ideas/test-day/runs) and Start AI (POST /api/broker/ai/model/warm, the browser's
// address of the server's /ai/model/warm), are refused to a viewer and a tester and pass for the owner. Today the
// middleware's deny-by-default (lib/service-write-routes.js viewOnlyRefused, middleware.js) protects both; these tests pin
// that, so a later allowlist change cannot expose them. Since T-3512 the owner is the web server's connection stamp
// (lib/peer-trust.mjs, server.mjs): a request is the owner only with the stamp "local" on a loopback host and no
// Tailscale login, or with an owner Tailscale login. Fixture headers only; no network.
import { afterEach, describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { PEER_HEADER, PEER_LOCAL, PEER_OTHER } from '../lib/peer-trust.mjs';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const ACTIONS = {
  'Test a day submit': { path: '/api/ideas/test-day/runs', writeProxy: '/api/service-write/ideas/test-day/runs' },
  'Start AI': { path: '/api/broker/ai/model/warm', writeProxy: '/api/service-write/broker/ai/model/warm' },
};

const post = (pathname, { host = 'localhost:3000', peer = PEER_LOCAL, login } = {}) => {
  const scheme = host.endsWith('.ts.net') ? 'https' : 'http';
  const headers = new Headers({ host, 'sec-fetch-site': 'same-origin', origin: `${scheme}://${host}`, 'content-type': 'application/json' });
  if (peer) headers.set(PEER_HEADER, peer);
  if (login) headers.set('tailscale-user-login', login);
  return new NextRequest(new URL(pathname, `${scheme}://${host}`), { method: 'POST', headers, body: '{"session":"2026-11-13"}' });
};

const VIEWERS = {
  'a backend container (stamp "other", forged loopback Host)': { host: 'localhost:3000', peer: PEER_OTHER },
  'a request with no connection stamp': { host: 'localhost:3000', peer: null },
  'the tailnet address with no login': { host: TS },
  'a loopback Host that carries a Tailscale login': { host: 'localhost:3000', login: 'friend@example.com' },
};

afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; });

describe('T-3548 a viewer and a tester are refused', () => {
  for (const [action, { path, writeProxy }] of Object.entries(ACTIONS)) {
    for (const [who, request] of Object.entries(VIEWERS)) {
      it(`${action}: ${who} gets 403, at the address and at the write proxy`, async () => {
        process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
        for (const p of [path, writeProxy]) {
          const response = await middleware(post(p, request));
          expect(response.status, p).toBe(403);
          expect(await response.json(), p).toEqual({ detail: 'View only from this device' });
        }
      });
    }

    it(`${action}: a tester (another tailnet login) gets 403`, async () => {
      process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
      for (const p of [path, writeProxy]) {
        const response = await middleware(post(p, { host: TS, login: 'friend@example.com' }));
        expect(response.status, p).toBe(403);
        expect(await response.json(), p).toEqual({ detail: 'View only from this device' });
      }
    });
  }
});

describe('T-3548 the owner passes', () => {
  for (const [action, { path, writeProxy }] of Object.entries(ACTIONS)) {
    it(`${action}: this PC (stamp "local", loopback Host) and the owner's Tailscale login reach the write proxy`, async () => {
      process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
      for (const request of [{ host: 'localhost:3000' }, { host: '127.0.0.1:4000' }, { host: TS, login: OWNER }]) {
        const response = await middleware(post(path, request));
        expect(response.status).toBe(200);
        expect(new URL(response.headers.get('x-middleware-rewrite')).pathname).toBe(writeProxy);
      }
    });
  }
});
