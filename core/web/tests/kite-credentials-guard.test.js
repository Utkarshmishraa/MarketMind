// T-083 / T-147: the Kite API key, secret and tokens never reach browser storage or a JSON body,
// and the browser never builds the Kite login URL itself. Fixture values only.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { GET as kiteLogin } from '../app/api/kite/login/route.js';
import { POST as saveCredentialsRoute } from '../app/api/kite/credentials/route.js';
import { KITE_LOGIN_PATH, saveKiteAppCredentials } from '../lib/api-client.js';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { viewOnlyRefused } from '../lib/service-write-routes.js';

const ROOT = join(__dirname, '..');
const SOURCE_DIRS = ['app', 'lib', 'components', 'hooks'];
const SENSITIVE = /secret|token|api_?key|password|passwd|credential|access/i;
const FAKE_KEY = 'fixturekey123456';

function sourceFiles(dir) {
  let out = [];
  let entries = [];
  try { entries = readdirSync(dir); } catch { return out; }
  for (const name of entries) {
    if (name === 'node_modules' || name.startsWith('.')) continue;
    const full = join(dir, name);
    if (statSync(full).isDirectory()) out = out.concat(sourceFiles(full));
    else if (/\.(js|jsx|ts|tsx)$/.test(name)) out.push(full);
  }
  return out;
}

// Returns the argument text of every `<storage>.<method>(...)` call, with balanced parentheses.
function storageCalls(text, methods) {
  const calls = [];
  const re = new RegExp(`(localStorage|sessionStorage)\\s*\\.\\s*(${methods.join('|')})\\s*\\(`, 'g');
  let match;
  while ((match = re.exec(text))) {
    let depth = 1;
    let i = re.lastIndex;
    while (i < text.length && depth > 0) {
      if (text[i] === '(') depth += 1;
      else if (text[i] === ')') depth -= 1;
      i += 1;
    }
    calls.push({ method: match[2], args: text.slice(re.lastIndex, i - 1) });
  }
  return calls;
}

const files = SOURCE_DIRS.flatMap((d) => sourceFiles(join(ROOT, d)));

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('T-083 browser storage guard', () => {
  it('scans the client sources', () => {
    expect(files.some((f) => f.endsWith(join('settings', 'KiteSection.jsx')))).toBe(true);
    expect(files.some((f) => f.endsWith(join('kite-callback', 'page.jsx')))).toBe(true);
  });

  it('never writes secret-like keys or values to localStorage/sessionStorage', () => {
    const offenders = [];
    for (const file of files) {
      for (const call of storageCalls(readFileSync(file, 'utf8'), ['setItem'])) {
        if (SENSITIVE.test(call.args)) offenders.push(`${relative(ROOT, file)}: setItem(${call.args.trim().slice(0, 80)})`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('never reads secret-like keys from browser storage', () => {
    const offenders = [];
    for (const file of files) {
      for (const call of storageCalls(readFileSync(file, 'utf8'), ['getItem'])) {
        if (SENSITIVE.test(call.args)) offenders.push(`${relative(ROOT, file)}: getItem(${call.args.trim().slice(0, 80)})`);
      }
    }
    expect(offenders).toEqual([]);
  });

  it('does not assign secrets through storage index or property syntax', () => {
    const offenders = files.filter((file) => /(localStorage|sessionStorage)\s*(\[[^\]]*(secret|token|api_?key)[^\]]*\]|\.\w*(secret|token|apikey)\w*)\s*=/i
      .test(readFileSync(file, 'utf8')));
    expect(offenders.map((f) => relative(ROOT, f))).toEqual([]);
  });

  it('builds no Kite login URL and reads no full API key in the browser', () => {
    for (const page of ['components/settings/KiteSection.jsx', 'app/kite-callback/page.jsx']) {
      const text = readFileSync(join(ROOT, page), 'utf8');
      expect(text).not.toMatch(/kite\.zerodha\.com\/connect\/login/);
      expect(text).not.toMatch(/kiteStatus\.apiKey\b(?!Hint)/);
      expect(text).not.toMatch(/(kiteResult|status)\??\.apiKey\b(?!Hint)/);
    }
  });
});

describe('T-147 Kite login route (server-side URL)', () => {
  it('redirects to the Kite login URL the server built', async () => {
    const location = `https://kite.zerodha.com/connect/login?api_key=${FAKE_KEY}&v=3`;
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 302, headers: { location } }));
    vi.stubGlobal('fetch', fetchMock);

    const res = await kiteLogin(new Request('http://localhost:3000/api/kite/login'));

    expect(res.status).toBe(302);
    expect(res.headers.get('location')).toBe(location);
    expect(res.headers.get('cache-control')).toBe('no-store');
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/kite\/login$/);
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ redirect: 'manual', cache: 'no-store' });
  });

  it('sends the user back to Settings when no key is saved', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{"detail":"x"}', { status: 409 })));
    const res = await kiteLogin(new Request('http://0.0.0.0:3000/api/kite/login'));
    expect(res.status).toBe(303);
    expect(res.headers.get('location')).toBe('/system?kite_error=no_saved_key');
  });

  it('refuses a redirect that is not the Kite login page', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 302, headers: { location: 'https://evil.example/login' } })));
    const res = await kiteLogin(new Request('http://0.0.0.0:3000/api/kite/login'));
    expect(res.headers.get('location')).toBe('/system?kite_error=unavailable');
  });

  it('handles the server being down', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('down')));
    const res = await kiteLogin(new Request('http://0.0.0.0:3000/api/kite/login'));
    expect(res.headers.get('location')).toBe('/system?kite_error=unavailable');
  });
});

describe('T-083 saveKiteAppCredentials', () => {
  it('posts the key and secret once to the same-origin filtered handler', async () => {
    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ saved: true, apiKeyHint: 'fixt…' }) }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await saveKiteAppCredentials({ api_key: FAKE_KEY, api_secret: 'fixture-secret' });

    expect(result).toEqual({ saved: true, apiKeyHint: 'fixt…' });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/kite/credentials');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({ api_key: FAKE_KEY, api_secret: 'fixture-secret' });
    expect(KITE_LOGIN_PATH).toBe('/api/kite/login');
  });

  it("surfaces the server's validation errors", async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({ detail: 'bad value' }) })));
    await expect(saveKiteAppCredentials({ api_key: 'x', api_secret: '' })).rejects.toThrow('bad value');
  });
});

describe('T-083 server-side credentials route', () => {
  it('saves on the server and returns only the non-sensitive confirmation fields', async () => {
    const fetchMock = vi.fn(async (_url, init) => {
      expect(init.method).toBe('POST');
      expect(JSON.parse(init.body)).toEqual({ api_key: FAKE_KEY, api_secret: 'fixture-secret' });
      return new Response(JSON.stringify({
        saved: true, hasApiKey: true, hasApiSecret: true, apiKeyHint: 'fixt…', api_key: FAKE_KEY,
        api_secret: 'fixture-secret',
      }), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    const request = new Request('http://localhost:3000/api/kite/credentials', {
      method: 'POST', headers: { 'content-type': 'application/json', host: 'localhost:3000', 'x-marketmind-peer': 'local' },
      body: JSON.stringify({ api_key: FAKE_KEY, api_secret: 'fixture-secret' }),
    });
    const res = await saveCredentialsRoute(request);
    const text = await res.text();

    expect(res.status).toBe(200);
    expect(res.headers.get('cache-control')).toBe('no-store');
    expect(text).not.toContain(FAKE_KEY);
    expect(text).not.toContain('fixture-secret');
    expect(JSON.parse(text)).toEqual({ saved: true, hasApiKey: true, apiKeyHint: 'fixt…' });
    expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8000/kite/credentials');
    expect(fetchMock.mock.calls[0][1].headers['x-marketmind-loopback-write']).toBe('1');   // the owner's mark
  });
});

// Committee review 13 Nov 2026 (security P1, action 3): the Kite key/secret save was reachable by a viewer (a ts.net Host
// with no login, a loopback Host carrying a login header, a MIA_ALLOWED_HOSTS name): middleware.js refused only proxied
// writes and /api/service-write. Now every non-GET /api route is refused unless the web server marks the request as the
// owner's; the route handler checks it too and only then sends the broker the owner's mark.
describe('owner-only writes on every /api route', () => {
  const TS = 'utkarsh-1.tailfa041a.ts.net';
  const OWNER = 'owner@example.com';
  const post = (path, { host = TS, login, body } = {}) => {
    const headers = new Headers({ host, 'sec-fetch-site': 'same-origin', origin: `https://${host}`, 'content-type': 'application/json', 'x-marketmind-peer': 'local' });   // T-3512: the web server's stamp for a connection from this PC
    if (login) headers.set('tailscale-user-login', login);
    return new NextRequest(new URL(path, `https://${host}`), { method: 'POST', headers, body: body ?? '{}' });
  };
  afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; delete process.env.MIA_ALLOWED_HOSTS; });

  it('middleware refuses a viewer or tester POST to /api/kite/credentials (old code: passed)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    process.env.MIA_ALLOWED_HOSTS = 'marketmind.lan';
    for (const who of [{}, { host: '127.0.0.1:4000', login: OWNER }, { host: 'marketmind.lan' }, { login: 'friend@example.com' }]) {
      const response = await middleware(post('/api/kite/credentials', who));
      expect(response.status, JSON.stringify(who)).toBe(403);
      expect(await response.json()).toEqual({ detail: 'View only from this device' });
    }
  });

  it('middleware refuses a viewer write to any /api route handler, any spelling; the idea asks are the owner only (owner 16 Nov 2026)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/api/shell/machine', '/api/kite/login', '/api/development/board', '/api/market-data/x',
      '/api/new-handler', '/api//kite/credentials', '/%61pi/kite/credentials', '/api/kite/%63redentials']) {
      expect((await middleware(post(path))).status, path).toBe(403);
    }
    for (const path of ['/api/broker/kite/complete'])
      expect((await middleware(post(path))).status, path).not.toBe(403);
    // owner 16 Nov 2026: the idea asks start work on the local AI: the owner only (the view-only rule itself refuses them)
    for (const path of ['/api/ideas/ask', '/api/ideas/ask/stream', '/api/ideas/desk/ai/ask', '/api/service-write/ideas/ask']) {
      expect(viewOnlyRefused('POST', path), path).toBe(true);
      expect((await middleware(post(path))).status, path).toBe(403);
    }
    expect(viewOnlyRefused('POST', '/api/kite/credentials')).toBe(true);
    expect(viewOnlyRefused('GET', '/api/kite/credentials')).toBe(false);
  });

  it('the owner (this PC, or a listed login) still saves', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const who of [{ host: '127.0.0.1:4000' }, { login: OWNER }])
      expect((await middleware(post('/api/kite/credentials', who))).status, JSON.stringify(who)).toBe(200);
  });

  it('the route handler refuses a non-owner itself and never calls the broker', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    for (const who of [{}, { login: 'friend@example.com' }, { host: '127.0.0.1:4000', login: OWNER }]) {
      const res = await saveCredentialsRoute(post('/api/kite/credentials', { ...who, body: JSON.stringify({ api_key: FAKE_KEY, api_secret: 's' }) }));
      expect(res.status, JSON.stringify(who)).toBe(403);
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
