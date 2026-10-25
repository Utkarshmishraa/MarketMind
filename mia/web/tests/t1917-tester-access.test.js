// T-1917 (owner 25 Oct): only the owner's Tailscale logins write; any other signed-in login is a tester who sees seven
// pages, view only. Unset list = every signed-in login is the owner (the behaviour before T-1917).
import { afterEach, describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { accessRole, ownerLogins, trustedWriter } from '../lib/host-guard.mjs';
import { pagesFor, testerPageAllowed } from '../components/shell/nav';
import { deskReadOnly } from '../components/desk/desk-core';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const headers = (host, login) => new Headers({ host, ...(login ? { 'tailscale-user-login': login } : {}) });
const request = (path, { method = 'GET', host = TS, login } = {}) => {
  const h = new Headers({ host, 'sec-fetch-site': 'same-origin' });
  if (login) h.set('tailscale-user-login', login);
  if (method !== 'GET') h.set('origin', `https://${host}`);
  return new NextRequest(new URL(path, `https://${host}`), { method, headers: h });
};

describe('accessRole', () => {
  const env = { MIA_OWNER_TAILSCALE_LOGINS: ` ${OWNER.toUpperCase()} , second@example.com` };
  it('reads the owner list case-insensitively; empty or unset is null', () => {
    expect([...ownerLogins(env)]).toEqual([OWNER, 'second@example.com']);
    expect(ownerLogins({})).toBeNull();
    expect(ownerLogins({ MIA_OWNER_TAILSCALE_LOGINS: ' , ' })).toBeNull();
  });
  it('owner = this PC or a listed login; tester = another tailnet login; viewer otherwise', () => {
    expect(accessRole(headers('127.0.0.1:4000'), env)).toBe('owner');
    expect(accessRole(headers(TS, 'Owner@Example.com'), env)).toBe('owner');
    expect(accessRole(headers(TS, 'friend@example.com'), env)).toBe('tester');
    expect(accessRole(headers(TS), env)).toBe('viewer');
    expect(accessRole(headers('127.0.0.1:4000', OWNER), env)).toBe('viewer');
    expect(accessRole(headers('evil.example', OWNER), env)).toBe('viewer');
    expect(trustedWriter(headers(TS, 'friend@example.com'), env)).toBe(false);
  });
  it('list unset: every signed-in tailnet login is the owner (before T-1917)', () => {
    expect(accessRole(headers(TS, 'friend@example.com'), {})).toBe('owner');
    expect(trustedWriter(headers(TS, 'friend@example.com'), {})).toBe(true);
  });
});

describe('tester pages', () => {
  it('allows the seven pages (System only as AI) and refuses the rest', () => {
    for (const path of ['/', '/dashboard', '/orchestrator', '/personal-trades', '/market-insight', '/insight', '/chart',
      '/backtesting', '/paper-ledger', '/system?tab=ai']) expect(testerPageAllowed(path), path).toBe(true);
    for (const path of ['/system', '/system?view=settings', '/news', '/development', '/portfolio', '/kite-callback', '/ui-fixture'])
      expect(testerPageAllowed(path), path).toBe(false);
    expect(pagesFor('tester').map(p => p.label)).toEqual(['Dashboard', 'Desk', 'Trades', 'Options', 'Charts', 'Backtest', 'AI']);
  });
  it('the Desk is read-only when the server says so', () => {
    const win = { location: { hostname: TS } };
    expect(deskReadOnly(win, { readOnly: true })).toBe(true);
    expect(deskReadOnly(win, { readOnly: false })).toBe(false);
  });
});

describe('/api/shell/machine', () => {
  afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; });
  it('returns the role from the request headers, never the login', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    const { GET } = await import('../app/api/shell/machine/route.js');
    const tester = await (await GET(request('/api/shell/machine', { login: 'friend@example.com' }))).json();
    expect(tester).toMatchObject({ access: 'tester', readOnly: true });
    expect(JSON.stringify(tester)).not.toContain('example.com');
    expect(await (await GET(request('/api/shell/machine', { login: OWNER }))).json()).toMatchObject({ access: 'owner', readOnly: false });
  });
});

describe('middleware for a tester', () => {
  afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; });
  const tester = { login: 'friend@example.com' };

  it('refuses other pages with a plain page, serves the seven', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/system', '/news', '/development', '/portfolio', '/system?view=jobs']) {
      const response = await middleware(request(path, tester));
      expect(response.status, path).toBe(403);
      expect(await response.text()).toContain('Not available on this screen');
    }
    for (const path of ['/dashboard', '/orchestrator', '/system?tab=ai', '/icon.svg', '/api/shell/machine',
      '/mia-backend/orchestrator/api/orchestrator/inbox']) expect((await middleware(request(path, tester))).status, path).toBe(200);
  });

  it('refuses every write (asking the AI too) and the Development board / Kite login APIs', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/mia-backend/orchestrator/api/orchestrator/inbox/1/approve', '/api/orchestrator/desk/ai/ask',
      '/mia-backend/server/broker/kite/complete']) {
      const response = await middleware(request(path, { ...tester, method: 'POST' }));
      expect(response.status, path).toBe(403);
      expect(await response.json()).toEqual({ detail: 'View only from this device' });
    }
    for (const path of ['/api/development/board', '/api/broker/kite/login', '/api/broker/kite/credentials'])
      expect((await middleware(request(path, tester))).status, path).toBe(403);
  });

  it('the owner login keeps every page and writes; unset list keeps today', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    expect((await middleware(request('/system', { login: OWNER }))).status).toBe(200);
    expect((await middleware(request('/mia-backend/orchestrator/api/orchestrator/inbox/1/approve', { login: OWNER, method: 'POST' }))).status).toBe(200);
    delete process.env.MIA_OWNER_TAILSCALE_LOGINS;
    expect((await middleware(request('/system', tester))).status).toBe(200);
    expect((await middleware(request('/mia-backend/orchestrator/api/orchestrator/inbox/1/approve', { ...tester, method: 'POST' }))).status).toBe(200);
  });
});
