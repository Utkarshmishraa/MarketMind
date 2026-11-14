// T-1917 (owner 25 Oct): only the owner's Tailscale logins write; any other signed-in login is a tester who sees seven
// pages, view only. Unset list = no signed-in login is the owner, only this PC (committee review 13 Nov 2026: fail closed).
import { afterEach, describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { accessRole, ownerLogins, trustedWriter } from '../lib/host-guard.mjs';
import { pagesFor, testerPageAllowed } from '../components/shell/nav';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const headers = (host, login) => new Headers({ host, 'x-marketmind-peer': 'local', ...(login ? { 'tailscale-user-login': login } : {}) });   // T-3512: the web server's stamp for a connection from this PC
const request = (path, { method = 'GET', host = TS, login } = {}) => {
  const h = new Headers({ host, 'sec-fetch-site': 'same-origin', 'x-marketmind-peer': 'local' });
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
  it('list unset or empty: fails closed, no tailnet login is the owner, this PC still is (committee review 13 Nov)', () => {
    for (const env of [{}, { MIA_OWNER_TAILSCALE_LOGINS: '' }, { MIA_OWNER_TAILSCALE_LOGINS: ' , ' }]) {
      expect(accessRole(headers(TS, 'friend@example.com'), env)).toBe('tester');   // old code: 'owner'
      expect(trustedWriter(headers(TS, 'friend@example.com'), env)).toBe(false);
      expect(accessRole(headers(TS), env)).toBe('viewer');
      expect(accessRole(headers('127.0.0.1:4000'), env)).toBe('owner');
    }
  });
});

describe('tester pages', () => {
  it('allows the six pages (AI is its own page, T-3409; no Desk, T-3383) and refuses the rest', () => {
    for (const path of ['/', '/dashboard', '/personal-trades', '/market-insight', '/insight', '/chart',
      '/backtesting', '/paper-ledger', '/ai', '/system?tab=ai']) expect(testerPageAllowed(path), path).toBe(true);   // the old AI address redirects to /ai
    for (const path of ['/orchestrator', '/system', '/system?view=setup', '/news', '/development', '/portfolio', '/kite-callback', '/ui-fixture'])
      expect(testerPageAllowed(path), path).toBe(false);
    expect(pagesFor('tester').map(p => p.label)).toEqual(['Dashboard', 'Trades', 'Options', 'Charts', 'Backtest', 'AI']);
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

  it('refuses other pages with a plain page, serves the six', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/orchestrator', '/system', '/news', '/development', '/portfolio', '/system?view=setup']) {
      const response = await middleware(request(path, tester));
      expect(response.status, path).toBe(403);
      expect(await response.text()).toContain('Not available on this screen');
    }
    for (const path of ['/dashboard', '/ai', '/system?tab=ai', '/icon.svg', '/api/shell/machine',
      '/api/ideas/operations/board']) expect((await middleware(request(path, tester))).status, path).toBe(200);
    // T-3383: the six pages open, but no trade idea, AI trade note or sizing read behind them
    expect((await middleware(request('/api/ideas/inbox', tester))).status).toBe(403);
  });

  it('refuses every write (asking the AI too) and the Development board / Kite login APIs', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/api/ideas/inbox/1/approve', '/api/ideas/desk/ai/ask',
      '/api/broker/kite/complete']) {
      const response = await middleware(request(path, { ...tester, method: 'POST' }));
      expect(response.status, path).toBe(403);
      expect(await response.json()).toEqual({ detail: 'View only from this device' });
    }
    for (const path of ['/api/development/board', '/api/kite/login', '/api/kite/credentials'])
      expect((await middleware(request(path, tester))).status, path).toBe(403);
  });

  it('the owner login keeps every page and writes; an unset list refuses every tailnet login (fail closed)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    expect((await middleware(request('/system', { login: OWNER }))).status).toBe(200);
    expect((await middleware(request('/api/ideas/inbox/1/approve', { login: OWNER, method: 'POST' }))).status).toBe(200);
    delete process.env.MIA_OWNER_TAILSCALE_LOGINS;
    for (const who of [tester, { login: OWNER }]) {   // old code: both 200 (every signed-in login was the owner)
      expect((await middleware(request('/system', who))).status).toBe(403);
      expect((await middleware(request('/api/ideas/inbox/1/approve', { ...who, method: 'POST' }))).status).toBe(403);
      expect((await middleware(request('/api/kite/credentials', { ...who, method: 'POST' }))).status).toBe(403);
    }
    expect((await middleware(request('/api/ideas/inbox/1/approve', { host: '127.0.0.1:4000', method: 'POST' }))).status).toBe(200);
  });
});
