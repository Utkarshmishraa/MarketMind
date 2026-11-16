// T-1917 (owner 25 Oct): only the owner's Tailscale logins write; any other signed-in login is a tester who sees (owner
// 16 Nov 2026) every page but System, view only. Unset list = no signed-in login is the owner, only this PC (committee review 13 Nov 2026: fail closed).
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

describe('tester pages (owner 16 Nov 2026: every page but System)', () => {
  it('allows every page and tab but System; the header shows all but System', () => {
    for (const path of ['/', '/home', '/ideas', '/trades', '/trades?tab=holdings', '/trades?tab=strategies', '/option-chain',
      '/charts', '/news', '/research', '/research?tab=paper', '/ai', '/ui-fixture']) expect(testerPageAllowed(path), path).toBe(true);
    for (const path of ['/system', '/system?view=setup', '/system?tab=ai', '/development', '/kite-callback', '/settings', '/logs'])
      expect(testerPageAllowed(path), path).toBe(false);
    expect(pagesFor('tester').map(p => p.label)).toEqual(['Home', 'Ideas', 'Trades', 'Option chain', 'Charts', 'News', 'Research', 'AI']);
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

  it('refuses the System pages with a plain page (any spelling), serves every other page', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/system', '/system?view=setup', '/logs', '/development', '/settings', '/kite-callback', '/%73ystem', '/system/', '/logs/x']) {
      const response = await middleware(request(path, tester));
      expect(response.status, path).toBe(403);
      expect(await response.text()).toContain('Not available on this screen');
    }
    for (const path of ['/home', '/ideas', '/option-chain', '/trades', '/trades?tab=holdings', '/news', '/ai', '/icon.svg',
      '/api/shell/machine', '/api/ideas/operations/board']) expect((await middleware(request(path, tester))).status, path).toBe(200);
  });

  it('reads ideas, AI notes, sizing and the trades of the owner with the owner-read mark (old code: 403)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/api/ideas/inbox', '/api/ideas/list?mode=live', '/api/ideas/desk/view', '/api/ideas/option-guide',
      '/api/ideas/ai-validations', '/api/trades/personal/view', '/api/trades/active', '/api/broker/zerodha/holdings']) {
      const response = await middleware(request(path, tester));
      expect(response.status, path).toBe(200);
      expect(response.headers.get('x-middleware-request-x-marketmind-owner-read'), path).toBe('1');
    }
    // a viewer (no Tailscale login) is still refused the owner's personal reads (fail closed)
    expect((await middleware(request('/api/trades/personal/view'))).status).toBe(403);
  });

  it('refuses every write (asking the AI too), every read that starts work, the reads of System and the Development board / Kite login APIs', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/api/ideas/inbox/1/approve', '/api/ideas/desk/ai/ask', '/api/ideas/ask', '/api/ideas/test-day/runs',
      '/api/ideas/setup-test/runs', '/api/ideas/backtest/variants', '/api/ideas/ui-prefs/switches/x', '/api/broker/kite/complete']) {
      const response = await middleware(request(path, { ...tester, method: 'POST' }));
      expect(response.status, path).toBe(403);
      expect(await response.json()).toEqual({ detail: 'View only from this device' });
    }
    for (const path of ['/api/broker/sources?refresh=true', '/api/broker/news/n1?refresh=1', '/api/broker/news?refresh=true']) {
      const response = await middleware(request(path, tester));
      expect(response.status, path).toBe(403);
      expect(await response.json()).toEqual({ detail: 'View only from this device' });
    }
    expect((await middleware(request('/api/broker/news?refresh=false', tester))).status).toBe(200);   // the News page's plain read
    for (const path of ['/api/development/board', '/api/kite/login', '/api/kite/credentials', '/api/ideas/operations/logs',
      '/api/ideas/operations/logs/day', '/api/ideas/system/kite-api', '/api/ideas/desk/ai/explain?idea_id=E1',
      '/api/broker/research/company/INFY/ask?q=why', '/api/broker/knowledge/search?q=x', '/api/ideas/%64esk/ai/explain'])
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
