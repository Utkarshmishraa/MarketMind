// T-3418 (owner 12 Nov 2026 22:40): the Kite API list on System › Kite and accounts is the owner's alone: the front
// door refuses its read for a tester and a viewer (the owner's read passes), a viewer cannot switch or test, and the
// card offers a switch and a Test only on the switchable read-only rows (a future row only its locked line).
// Fails on the old code: the read was not a private read (served to anyone) and no model existed.
import {afterEach, describe, expect, it} from 'vitest';
import {NextRequest} from 'next/server';
import {middleware} from '../middleware.js';
import {PRIVATE_LINE, privateReadRefused} from '../lib/owner-private.mjs';
import {docLines, filterButtons, filteredGroups, ownerOnlyRefusal, rowView, testLine} from '../components/system/kite-api-model';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const request = (path, {method = 'GET', login} = {}) => {
  const h = new Headers({host: TS, 'sec-fetch-site': 'same-origin', 'x-marketmind-peer': 'local'});   // T-3512: the web server's stamp for a connection from this PC
  if (login) h.set('tailscale-user-login', login);
  return new NextRequest(new URL(path, `https://${TS}`), {method, headers: h});
};

// SIMULATED list body (the shape the ideas Kite API read answers)
const BODY = {
  total: 3, counts: {used: 1, helpful: 0, future: 1, never: 1}, retrieved: '2026-11-12',
  groups: [
    {id: 'alerts', name: 'Alerts', source: 'https://kite.trade/docs/connect/v3/alerts/', rows: [
      {id: 'alerts', method: 'GET', path: '/alerts', status: 'used', status_word: 'Used', returns: 'Your own Kite alerts',
        note: '', where: ['the account reads'], rate: 'other',
        switch: {name: 'kite.alerts', on: false, own: true, set_at: '2026-11-12T22:50:00', set_by: 'owner on this PC'}, test: true},
      {id: 'alert_create', method: 'POST', path: '/alerts', status: 'future', status_word: 'Future', returns: 'Creates an alert',
        note: 'Future: needs the owner decision (order service)', where: [], rate: 'other', switch: {name: 'kite.x', on: true, own: true}, test: true},
    ]},
    {id: 'user', name: 'User and session', source: 'https://kite.trade/docs/connect/v3/user/', rows: [
      {id: 'session_logout', method: 'DELETE', path: '/session/token', status: 'never', status_word: 'Never', returns: 'Ends the token',
        note: 'Never wanted', where: [], rate: 'other', switch: null, test: false},
    ]},
  ],
};

describe('the Kite API list is owner only', () => {
  afterEach(() => { delete process.env.MM_OWNER_TAILSCALE_LOGINS; });

  it('refuses the read for a tester and a viewer, in any spelling', async () => {
    process.env.MM_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/api/ideas/system/kite-api', '/api/ideas/system/%6Bite-api', '/api/ideas/system/kite-api/']) {
      expect(privateReadRefused(path), path).toBe(true);
      for (const who of [{login: 'friend@example.com'}, {}]) {
        const response = await middleware(request(path, who));
        expect(response.status, path).toBe(403);
      }
    }
    const viewer = await middleware(request('/api/ideas/system/kite-api', {}));
    expect(await viewer.json()).toEqual({detail: PRIVATE_LINE, private: true});
  });

  it('serves the owner and refuses a viewer\'s switch or test', async () => {
    process.env.MM_OWNER_TAILSCALE_LOGINS = OWNER;
    expect((await middleware(request('/api/ideas/system/kite-api', {login: OWNER}))).status).not.toBe(403);
    for (const path of ['/api/ideas/system/kite-api/test/alerts', '/api/ideas/ui-prefs/switches/kite.alerts']) {
      expect((await middleware(request(path, {method: 'POST'}))).status, path).toBe(403);
    }
  });
});

describe('the card model', () => {
  it('filters by status with the counts and drops an empty area', () => {
    expect(filterButtons(BODY).map(b => `${b.id}:${b.count}`)).toEqual(['all:3', 'used:1', 'helpful:0', 'future:1', 'never:1']);
    // T-3967: an order change is not planned use: its chip reads 'Locked', never 'Future'
    expect(filterButtons(BODY).find(b => b.id === 'future').label).toBe('Locked');
    expect(filteredGroups(BODY, 'all').map(g => g.rows.length)).toEqual([2, 1]);
    expect(filteredGroups(BODY, 'never').map(g => g.id)).toEqual(['user']);
    expect(filteredGroups(BODY, 'helpful')).toEqual([]);
  });

  it('gives a switch and a Test only to a switchable read, never to a future row', () => {
    const [alerts, create] = BODY.groups[0].rows.map(rowView);
    expect(alerts).toMatchObject({switchName: 'kite.alerts', switchOn: false, canTest: true, where: 'the account reads'});
    expect(alerts.switchChanged).toContain('owner on this PC');
    expect(create).toMatchObject({switchName: null, switchOn: null, canTest: false, note: 'Future: needs the owner decision (order service)'});
  });

  it('shows an API the app needs as always on with no switch, and every row opens its documentation', () => {
    const quote = rowView({id: 'quote', method: 'GET', path: '/quote', status: 'used', status_word: 'Used', returns: 'Full snapshot',
      where: ['the market-data gateway'], always_on: true, always_on_line: 'Always on — the app needs it',
      switch: {name: 'kite.quote', on: true, own: true}, test: false,
      doc: {does: 'Full snapshot', inputs: 'i (up to 500)', fields: 'last_price, ohlc, depth', rate_limit: '1 request a second',
        url: 'https://kite.trade/docs/connect/v3/market-quotes/', retrieved: '2026-11-12', use: 'the market-data gateway'}});
    expect(quote).toMatchObject({alwaysOn: true, alwaysOnLine: 'Always on — the app needs it', switchName: null, canTest: false});
    expect(quote.doc.lines.map(([label]) => label)).toEqual(['What it does', 'Inputs', 'Returns', 'Rate limit', 'How MarketMind uses it']);
    expect(quote.doc).toMatchObject({url: 'https://kite.trade/docs/connect/v3/market-quotes/', retrieved: 'Thu 12 Nov'});   // UI refinement X9
    expect(docLines({does: '20-level depth', inputs: '-', fields: '-'}).lines).toEqual([['What it does', '20-level depth']]);
  });

  it('says a test answer as status, time and summary', () => {
    expect(testLine({status: 'ok', ms: 41, summary: '3 alerts'})).toBe('OK · 41 ms · 3 alerts');
    expect(testLine({status: 'switched_off', ms: 0, summary: 'Switched off by the owner'})).toBe('Switched off · 0 ms · Switched off by the owner');
    expect(testLine({status: 'TOKEN_EXPIRED', ms: 12, summary: 'Kite did not answer'})).toBe('Failed (TOKEN_EXPIRED) · 12 ms · Kite did not answer');
    expect(ownerOnlyRefusal({status: 403})).toBe(true);
    expect(ownerOnlyRefusal({status: 503})).toBe(false);
  });
});
