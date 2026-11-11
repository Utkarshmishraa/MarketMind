// T-3313 (owner 12 Nov 2026): a further Kite account is tracked apart. Its login names it (the id rides back from Kite in
// redirect_params), every primary call is exactly as before, and the Trades totals say "All accounts" with one tile per
// account only when more than one is registered. Fixture values only; no network.
import { afterEach, describe, expect, it, vi } from 'vitest';

import { GET as kiteLogin } from '../app/api/kite/login/route.js';
import { callbackAccount, consumeRequestToken } from '../app/kite-callback/consume.js';
import { completeKiteWithSavedSecret, saveKiteAppCredentials } from '../lib/api-client.js';
import { kiteAccountParam } from '../lib/server/broker/broker-controller.js';
import { totalsKpis } from '../lib/trade-totals.js';

afterEach(() => vi.unstubAllGlobals());

function fakeWindow(href) {
  const url = new URL(href);
  const win = {
    location: { pathname: url.pathname, search: url.search, hash: url.hash, href },
    history: { state: null, replaceState: vi.fn((state, _t, next) => {
      const u = new URL(next, 'http://127.0.0.1:3000');
      Object.assign(win.location, { pathname: u.pathname, search: u.search, hash: u.hash, href: u.href });
    }) },
  };
  return win;
}

describe('T-3313 the callback knows which account logged in', () => {
  it('reads the account id from the callback and strips it with the token', () => {
    const win = fakeWindow('http://127.0.0.1:3000/kite-callback?request_token=fixtureReq&status=success&account=second');
    expect(consumeRequestToken(win)).toMatchObject({ token: 'fixtureReq', account: 'second', stripped: true });
    expect(win.location.search).toBe('');
  });
  it('a callback without an id (or with a bad one) is the primary account, as before', () => {
    expect(consumeRequestToken(fakeWindow('http://127.0.0.1:3000/kite-callback?request_token=r1')).account).toBe('');
    expect(callbackAccount('../x')).toBe('');
    expect(callbackAccount('primary')).toBe('');
    expect(kiteAccountParam('Second')).toBe('');
  });
});

describe('T-3313 account requests', () => {
  it('the primary account sends exactly the old bodies; a further account names itself', async () => {
    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ connected: true, saved: true }) }));
    vi.stubGlobal('fetch', fetchMock);
    await completeKiteWithSavedSecret('fixtureReq');
    await completeKiteWithSavedSecret('fixtureReq', 'second');
    await saveKiteAppCredentials({ api_key: 'fixturekey', api_secret: 'fixturesecret' });
    await saveKiteAppCredentials({ api_key: 'fixturekey', api_secret: 'fixturesecret', account: 'second' });
    const bodies = fetchMock.mock.calls.map(([, init]) => JSON.parse(init.body));
    expect(bodies[0]).toEqual({ request_token: 'fixtureReq' });
    expect(bodies[1]).toEqual({ request_token: 'fixtureReq', account: 'second' });
    expect(bodies[2]).toEqual({ api_key: 'fixturekey', api_secret: 'fixturesecret' });
    expect(bodies[3]).toEqual({ api_key: 'fixturekey', api_secret: 'fixturesecret', account: 'second' });
  });
  it('the login route passes a further account to the broker and nothing for the primary', async () => {
    const location = 'https://kite.zerodha.com/connect/login?api_key=fixturekey&v=3';
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 302, headers: { location } }));
    vi.stubGlobal('fetch', fetchMock);
    await kiteLogin(new Request('http://localhost:3000/api/kite/login'));
    await kiteLogin(new Request('http://localhost:3000/api/kite/login?account=second'));
    await kiteLogin(new Request('http://localhost:3000/api/kite/login?account=../evil'));
    const urls = fetchMock.mock.calls.map(([url]) => url);
    expect(urls[0]).toMatch(/\/kite\/login$/);
    expect(urls[1]).toMatch(/\/kite\/login\?account=second$/);
    expect(urls[2]).toMatch(/\/kite\/login$/);
  });
});

describe('T-3313 Trades totals per account', () => {
  const totals = { today: { net: 300, open: 100, word: 'live', is_today: true }, week: { net: 900, trades: 2 } };
  it('one account: the tiles are as before', () => {
    expect(totalsKpis(totals).map(t => t.label)).toEqual(['Net today', 'Open P&L', 'Net this week']);
  });
  it('two accounts: the total says so and each account has its own tile', () => {
    const two = { ...totals, today: { ...totals.today, scope: 'All accounts (Account A + Account B)',
      accounts: [{ label: 'Account A', net: 100, word: 'live' }, { label: 'Account B', net: 200, word: 'live' }] } };
    const tiles = totalsKpis(two);
    expect(tiles.map(t => t.label)).toEqual(['Net today · All accounts (Account A + Account B)', 'Net today · Account A',
      'Net today · Account B', 'Open P&L · All accounts (Account A + Account B)',
      'Net this week · All accounts (Account A + Account B)']);
    expect(tiles.slice(1, 3).map(t => t.numeric)).toEqual([100, 200]);
  });
});
