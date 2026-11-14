// T-1981 (owner 26 Oct 2026): testers must not see the owner's trades or P&L anywhere. The front door (middleware.js +
// lib/owner-private.mjs) refuses every personal read and (T-3383) every trade idea, AI trade note and sizing read for
// anyone who is not the owner (tester, viewer: fail closed); the owner is unchanged.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { OWNER_ONLY_LINE, PRIVATE_LINE, ownerOnlyRefused, privateReadRefused } from '../lib/owner-private.mjs';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const request = (path, { host = TS, login } = {}) => {
  const h = new Headers({ host, 'sec-fetch-site': 'same-origin', 'x-marketmind-peer': 'local' });   // T-3512: the web server's stamp for a connection from this PC
  if (login) h.set('tailscale-user-login', login);
  return new NextRequest(new URL(path, `https://${host}`), { method: 'GET', headers: h });
};
const TESTER = { login: 'friend@example.com' };
const VIEWER = {};   // a ts.net request with no signed-in login: not the owner

// every personal read the pages make (lib/personal-trades.js, lib/day-summary.js, components/personal, the alert bar's
// risk-day, Session's risk-budget, chart trades, Holdings / orders / broker account)
const REFUSED = [
  '/api/trades/personal/positions?status=open',
  '/api/trades/personal/positions?status=all',
  '/api/trades/personal/closed?from=2026-10-01&to=2026-10-26',
  '/api/trades/personal/prices',
  '/api/trades/personal/day',
  '/api/trades/analytics?period=month',
  '/api/trades/manual-trades?session=2026-10-26',
  '/api/trades/risk-day',
  '/api/ideas/personal/positions',
  '/api/ideas/personal/closed-trades',
  '/api/ideas/personal/day-review?date=2026-10-26',
  '/api/ideas/personal/summary',
  '/api/ideas/risk-day',
  '/api/ideas/risk-budget',
  '/api/broker/portfolio/holdings',
  '/api/broker/orders',
  '/api/broker/zerodha/positions',
  '/api/broker/zerodha/holdings',
  '/api/broker/zerodha/holdings/mutual-funds',   // T-3584: Kite mutual funds and SIPs per account
  '/api/broker/zerodha/portfolio-analysis',
  // T-2508 R2: the broker's own personal Kite reads and the finance reads (found by tests/ops/test_t2508_front_door_privacy.py)
  '/api/broker/kite/positions',
  '/api/broker/kite/orders',
  '/api/broker/kite/orders/history?order_id=1',
  '/api/broker/kite/trades/history?from=2026-10-01&to=2026-10-31',
  '/api/broker/kite/trade-journal',
  '/api/broker/kite/margins',
  '/api/broker/kite/gtts',
  '/api/broker/finance/transactions',
  '/api/broker/ws/portfolio',
];
const rewriteOf = (response) => {
  const to = response.headers.get('x-middleware-rewrite');
  return to ? new URL(to).pathname : null;
};

// T-3383 (compliance: owner 30 Oct no public broadcast; SEBI RA review 12 Nov): trade ideas with levels, AI trade notes
// and sizing, owner only. The T-1981 mixed reads (served stripped before) are refused whole since: each is an idea read.
const OWNER_ONLY = [
  '/api/ideas/monitor?mode=live&view=desk',
  '/api/ideas/monitor?mode=live&view=alerts',
  '/api/ideas/inbox',
  '/api/ideas/inbox/ev-1?mode=live',
  '/api/ideas/alerts',
  '/api/ideas/alerts/history?date=2026-10-26',
  '/api/ideas/desk/view',   // T-3266: the Desk's one read
  '/api/ideas/desk/view?testRun=run-1',
  '/api/ideas/day-review',
  '/api/ideas/desk/idea/E1',   // owner 9 Nov: the selected idea's case cards (levels, plan, size)
  '/api/ideas/list?mode=live&limit=400&session=latest&carry=true',
  '/api/ideas/list/top',
  '/api/ideas/list/index-near-misses',
  '/api/ideas/list/I1/chart',
  '/api/ideas/list/I1/review',
  '/api/ideas/next-up',
  '/api/ideas/premarket-plan',
  '/api/ideas/premarket-plan/watchlist-live',
  '/api/ideas/signals',
  '/api/ideas/signal-engine',
  '/api/ideas/scanner',
  '/api/ideas/events',
  '/api/ideas/evidence/D1',
  '/api/ideas/history',
  '/api/ideas/paper-trades',
  '/api/ideas/paper-today',
  '/api/ideas/paper-ledger/sessions/2026-11-13',
  '/api/ideas/performance/records',
  '/api/ideas/desk/ai/explain?event_id=E1',   // AI trade notes
  '/api/ideas/ai-validations',
  '/api/ideas/ask/evidence?symbol=NIFTY',
  '/api/ideas/option-guide?symbol=NIFTY&side=BUY&stop=100',   // sizing: the strike and its fit to the day budget
  '/api/trades/active',
  '/api/trades/paper-log',
  '/api/broker/wealth/recommendations',
  '/api/broker/wealth/recommendations/INFY',
  '/api/broker/tickers/alerts',
  '/api/broker/tickers/crossovers',
  '/api/broker/tickers/INFY/analysis',
];
// the AI asks a viewer could send before (lib/service-write-routes.js VIEW_ONLY_ALLOWED), at both of their addresses
const OWNER_ONLY_ASKS = ['/api/ideas/desk/ai/ask', '/api/ideas/ask', '/api/ideas/ask/stream',
  '/api/service-write/ideas/desk/ai/ask', '/api/service-write/ideas/ask/stream'];
const post = (path, who) => {
  const r = request(path, who);
  return new NextRequest(r.url, { method: 'POST', headers: r.headers, body: '{}' });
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

  it('T-3383: refuses every trade idea, AI trade note and sizing read for a tester and a viewer', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const who of [TESTER, VIEWER]) {
      for (const path of OWNER_ONLY) {
        const response = await middleware(request(path, who));
        expect(response.status, path).toBe(403);
        expect(rewriteOf(response), path).toBe(null);
        expect(await response.json(), path).toEqual({ detail: OWNER_ONLY_LINE, private: true });
      }
    }
  });

  it('T-3383: refuses a viewer\'s AI ask at both addresses (it was a view-only write before)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of OWNER_ONLY_ASKS) {
      const response = await middleware(post(path, VIEWER));
      expect(response.status, path).toBe(403);
      expect(await response.json(), path).toEqual({ detail: OWNER_ONLY_LINE, private: true });
      expect(ownerOnlyRefused(path), path).toBe(true);
    }
  });

  it('leaves the owner (listed login and this PC) unchanged', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const who of [{ login: OWNER }, { host: '127.0.0.1:4000' }]) {
      for (const path of [...REFUSED, ...OWNER_ONLY]) {
        const response = await middleware(request(path, who));
        expect(response.status, path).toBe(200);
        expect(rewriteOf(response), path).toBe(null);
        expect(response.headers.get('x-middleware-request-x-marketmind-owner-read'), path).toBe('1');
      }
    }
  });

  it('T-2498: refuses any spelling of a private read (percent-encoded, repeated or trailing slashes)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    const ENCODED = [
      '/api/ideas/%70ersonal/summary',
      '/api/ideas/personal%2Fsummary',
      '/api/ideas/%2570ersonal/summary',
      '/api/trades/%70ersonal/positions?status=open',
      '/api/ideas/risk-day/',
      '/api/broker/%7Aerodha/holdings',
      '/api/broker/%70ortfolio/holdings',
      '/api/%62roker/kite/positions',
      '/api/broker//kite/%70ositions/',
    ];
    const MALFORMED = '/api/ideas/%E0%A4%A/summary';   // cannot be decoded: fail closed
    for (const who of [TESTER, VIEWER]) {
      for (const path of ENCODED) {
        const response = await middleware(request(path, who));
        expect(response.status, path).toBe(403);
        expect(await response.json(), path).toEqual({ detail: PRIVATE_LINE, private: true });
      }
      expect((await middleware(request(MALFORMED, who))).status).toBe(403);
      // T-3383: the once-stripped reads, in any spelling, are refused whole
      for (const path of ['/api/ideas/%6Donitor?mode=live&view=desk', '/api/ideas/alerts%2Fhistory?date=2026-10-30',
        '/api/ideas/monitor/', '/api/ideas//desk/%76iew', '/api/%69deas/list/top']) {
        const response = await middleware(request(path, who));
        expect(response.status, path).toBe(403);
        expect(await response.json(), path).toEqual({ detail: OWNER_ONLY_LINE, private: true });
      }
    }
  });

  it('passes the ops and market data reads a tester page needs', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/api/ideas/list/status', '/api/ideas/list/stock-profiles', '/api/ideas/list/why-quiet',
      '/api/ideas/backtest/view/families', '/api/ideas/operations/board', '/api/ideas/market/indices',
      '/api/broker/zerodha/chart/view', '/api/broker/zerodha/prices/stream', '/api/broker/news', '/api/market-data/status']) {
      expect(privateReadRefused(new URL(path, 'https://x').pathname), path).toBe(false);
      expect(ownerOnlyRefused(new URL(path, 'https://x').pathname), path).toBe(false);
      const response = await middleware(request(path, TESTER));
      expect(response.status, path).toBe(200);
      expect(response.headers.get('x-middleware-request-x-marketmind-owner-read'), path).toBe(null);   // no owner mark
    }
  });
});
