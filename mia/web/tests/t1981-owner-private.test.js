// T-1981 (owner 26 Oct 2026): testers must not see the owner's trades or P&L anywhere. The front door (middleware.js +
// lib/owner-private.mjs) refuses every personal read and strips every mixed decisions read for anyone who is not the
// owner (tester, viewer: fail closed); the owner is unchanged.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { PRIVATE_LINE, privateReadRefused, privateStripPath, stripPrivate } from '../lib/owner-private.mjs';
import { GET as privateRead } from '../app/api/private-read/[...path]/route.js';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const request = (path, { host = TS, login } = {}) => {
  const h = new Headers({ host, 'sec-fetch-site': 'same-origin' });
  if (login) h.set('tailscale-user-login', login);
  return new NextRequest(new URL(path, `https://${host}`), { method: 'GET', headers: h });
};
const TESTER = { login: 'friend@example.com' };
const VIEWER = {};   // a ts.net request with no signed-in login: not the owner

// every personal read the pages make (lib/personal-trades.js, lib/day-summary.js, components/personal, the alert bar's
// risk-day, Session's risk-budget, chart trades, Holdings / orders / broker account)
const REFUSED = [
  '/mia-backend/tracker/api/tracker/personal/positions?status=open',
  '/mia-backend/tracker/api/tracker/personal/positions?status=all',
  '/mia-backend/tracker/api/tracker/personal/trades?from=2026-10-01&to=2026-10-26',
  '/mia-backend/tracker/api/tracker/personal/prices',
  '/mia-backend/tracker/api/tracker/personal/day',
  '/mia-backend/tracker/api/tracker/analytics?period=month',
  '/mia-backend/tracker/api/tracker/manual-trades?session=2026-10-26',
  '/mia-backend/tracker/api/tracker/risk-day',
  '/mia-backend/orchestrator/api/orchestrator/personal/positions',
  '/mia-backend/orchestrator/api/orchestrator/personal/closed-trades',
  '/mia-backend/orchestrator/api/orchestrator/personal/day-review?date=2026-10-26',
  '/mia-backend/orchestrator/api/orchestrator/personal/summary',
  '/mia-backend/orchestrator/api/orchestrator/risk-day',
  '/mia-backend/orchestrator/api/orchestrator/risk-budget',
  '/mia-backend/orchestrator/api/orchestrator/desk/ai/debrief?date=2026-10-30',   // T-2498: written from the owner's trades
  '/api/portfolio/holdings',
  '/api/orders',
  '/api/zerodha/positions',
  '/mia-backend/server/zerodha/holdings',
];
const STRIPPED = {
  '/mia-backend/orchestrator/api/orchestrator/monitor?mode=live&view=desk': '/api/private-read/monitor',
  '/mia-backend/orchestrator/api/orchestrator/monitor?mode=live&view=alerts': '/api/private-read/monitor',
  '/mia-backend/orchestrator/api/orchestrator/inbox': '/api/private-read/inbox',
  '/mia-backend/orchestrator/api/orchestrator/inbox/ev-1?mode=live': '/api/private-read/inbox/ev-1',
  '/mia-backend/orchestrator/api/orchestrator/alerts': '/api/private-read/alerts',
  '/mia-backend/orchestrator/api/orchestrator/alerts/history?date=2026-10-26': '/api/private-read/alerts/history',
  '/mia-backend/orchestrator/api/orchestrator/session-outcomes': '/api/private-read/session-outcomes',
  '/mia-backend/orchestrator/api/orchestrator/day-review': '/api/private-read/day-review',
};
const rewriteOf = (response) => {
  const to = response.headers.get('x-middleware-rewrite');
  return to ? new URL(to).pathname : null;
};

describe('the front door keeps the owner trades private', () => {
  afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; vi.unstubAllGlobals(); });

  it('refuses every personal read for a tester and a viewer, with the plain reason', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const who of [TESTER, VIEWER]) {
      for (const path of REFUSED) {
        const response = await middleware(request(path, who));
        expect(response.status, path).toBe(403);
        expect(await response.json(), path).toEqual({ detail: PRIVATE_LINE, private: true });
      }
    }
  });

  it('serves every mixed decisions read stripped for a tester', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const [path, to] of Object.entries(STRIPPED)) {
      const response = await middleware(request(path, TESTER));
      expect(rewriteOf(response), path).toBe(to);
    }
  });

  it('leaves the owner (listed login and this PC) unchanged', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const who of [{ login: OWNER }, { host: '127.0.0.1:4000' }]) {
      for (const path of [...REFUSED, ...Object.keys(STRIPPED)]) {
        const response = await middleware(request(path, who));
        expect(response.status, path).toBe(200);
        expect(rewriteOf(response), path).toBe(null);
      }
    }
  });

  it('T-2498: refuses or strips any spelling of a private read (percent-encoded, repeated or trailing slashes)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    const ENCODED = [
      '/mia-backend/orchestrator/api/orchestrator/%70ersonal/summary',
      '/mia-backend/orchestrator/api/orchestrator/personal%2Fsummary',
      '/mia-backend/orchestrator/api/orchestrator/%2570ersonal/summary',
      '/mia-backend/tracker/api/tracker/%70ersonal/positions?status=open',
      '/mia-backend/orchestrator/api/orchestrator/risk-day/',
      '/mia-backend/server/%7Aerodha/holdings',
      '/api/%70ortfolio/holdings',
    ];
    const MALFORMED = '/mia-backend/orchestrator/api/orchestrator/%E0%A4%A/summary';   // cannot be decoded: fail closed
    for (const who of [TESTER, VIEWER]) {
      for (const path of ENCODED) {
        const response = await middleware(request(path, who));
        expect(response.status, path).toBe(403);
        expect(await response.json(), path).toEqual({ detail: PRIVATE_LINE, private: true });
      }
      expect((await middleware(request(MALFORMED, who))).status).toBe(403);
      for (const [path, to] of [['/mia-backend/orchestrator/api/orchestrator/%6Donitor?mode=live&view=desk', '/api/private-read/monitor'],
        ['/mia-backend/orchestrator/api/orchestrator/alerts%2Fhistory?date=2026-10-30', '/api/private-read/alerts/history'],
        ['/mia-backend/orchestrator/api/orchestrator/monitor/', '/api/private-read/monitor']]) {
        expect(rewriteOf(await middleware(request(path, who)))?.replace(/\/$/, ''), path).toBe(to);   // Next keeps a trailing slash
      }
    }
  });

  it('passes the shared market reads a tester page needs', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/mia-backend/orchestrator/api/orchestrator/ideas', '/mia-backend/orchestrator/api/orchestrator/backtest/families',
      '/mia-backend/server/zerodha/prices/stream', '/api/market-insight/status']) {
      expect(privateReadRefused(new URL(path, 'https://x').pathname), path).toBe(false);
      expect(privateStripPath(new URL(path, 'https://x').pathname), path).toBe(null);
    }
  });
});

const MONITOR = {
  mode: 'LIVE',
  active: [{ key: 'pos-1', name: 'NIFTY 22700 CE', avg_price: 120, ltp: 131, pnl: 715 }],
  closed_today: { count: 24, gross_pnl: 2186, items: [{ key: 'pos-0', pnl: 2186 }] },
  waiting: [{ link_id: 'l1', idea_id: 'i1' }],
  queue: { items: [{ event_id: 'e1', category: 'IDEA', title: 'NIFTY breakout' }], held: [] },
  alerts: [{ event_id: 'a1', category: 'IDEA', title: 'new idea' },
    { event_id: 'a2', category: 'PERSONAL_TRADE', title: 'your stop is near' },
    { event_id: 'a3', category: 'TRADE', position_id: 'pos-1', title: 'target 1' }],
  alerts_derived: [{ alert_key: 'd1', kind: 'STOP_NEAR', position_id: 'pos-1' }, { alert_key: 'd2', kind: 'FEED' }],
  counts: { active: 1, waiting: 1 },
  items: [{ idea_id: 'i9', journal: { taken: true, link: { position_id: 'pos-1' }, personal_match: { taken: true } } }],
  summary: { taken: { hits: 3 }, not_taken: { hits: 1 }, ideas: 4 },
  personal_match_basis: { status: 'OK', positions: 2 },
};

describe('stripPrivate', () => {
  it('drops the owner positions, personal alerts, P&L and taken-trade links; keeps the ideas', () => {
    const out = stripPrivate(MONITOR);
    expect(out.active).toEqual([]);
    expect(out.closed_today).toBeUndefined();
    expect(out.alerts.map((a) => a.event_id)).toEqual(['a1']);
    expect(out.alerts_derived.map((a) => a.alert_key)).toEqual(['d2']);
    expect(out.counts).toEqual({ active: null, waiting: 1 });
    expect(out.items[0]).toEqual({ idea_id: 'i9', journal: { link: null } });
    expect(out.summary).toEqual({ ideas: 4 });
    expect(out.personal_match_basis).toBeUndefined();
    expect(out.queue.items).toEqual(MONITOR.queue.items);
    expect(out.waiting).toEqual(MONITOR.waiting);
    expect(JSON.stringify(out)).not.toMatch(/2186|715|pos-1|pos-0/);
  });
});

describe('the strip handler', () => {
  afterEach(() => { vi.unstubAllGlobals(); delete process.env.ORCHESTRATOR_INTERNAL_URL; });
  const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

  it('serves the decisions body stripped, and refuses a personal event or a body it cannot strip', async () => {
    process.env.ORCHESTRATOR_INTERNAL_URL = 'http://decisions:8001';
    const fetch = vi.fn(async () => json(MONITOR));
    vi.stubGlobal('fetch', fetch);
    const response = await privateRead(new Request('https://x/api/private-read/monitor?mode=live&view=desk'), { params: { path: ['monitor'] } });
    expect(fetch.mock.calls[0][0]).toBe('http://decisions:8001/api/orchestrator/monitor?mode=live&view=desk');
    const body = await response.json();
    expect(body.active).toEqual([]);
    expect(body.private_to_owner).toBe(PRIVATE_LINE);
    expect(JSON.stringify(body)).not.toMatch(/2186|pos-1/);

    vi.stubGlobal('fetch', vi.fn(async () => json({ item: { event_id: 'e', category: 'PERSONAL_TRADE' } })));
    expect((await privateRead(new Request('https://x/api/private-read/inbox/e'), { params: { path: ['inbox', 'e'] } })).status).toBe(403);
    vi.stubGlobal('fetch', vi.fn(async () => new Response('a,b\n', { headers: { 'content-type': 'text/csv' } })));
    expect((await privateRead(new Request('https://x/api/private-read/alerts/history.csv'), { params: { path: ['alerts', 'history.csv'] } })).status).toBe(403);
    expect((await privateRead(new Request('https://x/api/private-read/personal/positions'), { params: { path: ['personal', 'positions'] } })).status).toBe(403);
  });
});
