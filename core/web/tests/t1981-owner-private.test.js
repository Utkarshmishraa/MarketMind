// T-1981 (owner 26 Oct 2026): the owner's trades and P&L are private. The front door (middleware.js +
// lib/owner-private.mjs) refuses every personal read and (T-3383) every trade idea, AI trade note and sizing read for a
// viewer or an unknown role (fail closed). Owner 16 Nov 2026: a tester (a Tailscale login that is not the owner's) reads
// them like the owner: one list, one role check; the owner is unchanged.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '../middleware.js';
import { PRIVATE_LINE, privateReadRefused, seesOwnerTrades } from '../lib/owner-private.mjs';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const request = (path, { host = TS, login } = {}) => {
  const h = new Headers({ host, 'sec-fetch-site': 'same-origin', 'x-marketmind-peer': 'local' });   // T-3512: the web server's stamp for a connection from this PC
  if (login) h.set('tailscale-user-login', login);
  return new NextRequest(new URL(path, `https://${host}`), { method: 'GET', headers: h });
};
const TESTER = { login: 'friend@example.com' };
const VIEWER = {};   // a ts.net request with no signed-in login: not the owner

// every personal read the pages make (lib/personal-trades.ts, lib/day-summary.js, components/personal, the alert bar's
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
  '/api/trades/active',   // the Tracker's tracked trades (owner-only under T-3383; personal since 16 Nov 2026)
];
const rewriteOf = (response) => {
  const to = response.headers.get('x-middleware-rewrite');
  return to ? new URL(to).pathname : null;
};

// T-3383: trade ideas with levels, AI trade notes and sizing: refused for a viewer; owner 16 Nov 2026: a tester reads
// them. The AI explanation is generated on read, so a tester is refused it as work (tests/t1917-tester-access.test.js).
const IDEA_READS = [
  '/api/ideas/monitor?mode=live&view=desk',
  '/api/ideas/monitor?mode=live&view=alerts',
  '/api/ideas/inbox',
  '/api/ideas/inbox/ev-1?mode=live',
  '/api/ideas/alerts',
  '/api/ideas/alerts/history?date=2026-10-26',
  '/api/ideas/desk/view',
  '/api/ideas/desk/view?testRun=run-1',
  '/api/ideas/day-review',
  '/api/ideas/desk/idea/E1',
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
  '/api/ideas/ai-validations',
  '/api/ideas/ask/evidence?symbol=NIFTY',
  '/api/ideas/option-guide?symbol=NIFTY&side=BUY&stop=100',
  '/api/trades/paper-log',
];

describe('the front door keeps the owner trades private', () => {
  afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; vi.unstubAllGlobals(); });

  it('refuses every personal read for a viewer, with the plain reason; a tester reads them with the owner mark', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of REFUSED) {
      const response = await middleware(request(path, VIEWER));
      expect(response.status, path).toBe(403);
      expect(await response.json(), path).toEqual({ detail: PRIVATE_LINE, private: true });
      const tester = await middleware(request(path, TESTER));   // old code: 403
      expect(tester.status, path).toBe(200);
      expect(tester.headers.get('x-middleware-request-x-marketmind-owner-read'), path).toBe('1');
    }
    expect(['owner', 'tester', 'viewer', '', undefined].map(seesOwnerTrades)).toEqual([true, true, false, false, false]);
  });

  it('every trade idea, AI trade note and sizing read: a tester gets it (old code: 403), a viewer is refused (T-3383)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of IDEA_READS) {
      const tester = await middleware(request(path, TESTER));
      expect(tester.status, path).toBe(200);
      expect(rewriteOf(tester), path).toBe(null);
      expect(tester.headers.get('x-middleware-request-x-marketmind-owner-read'), path).toBe('1');
      const viewer = await middleware(request(path, VIEWER));
      expect(viewer.status, path).toBe(403);
      expect(await viewer.json(), path).toEqual({ detail: PRIVATE_LINE, private: true });
    }
    // any spelling, and the AI explanation, for a viewer
    for (const path of ['/api/ideas/%6Donitor?mode=live&view=desk', '/api/ideas//desk/%76iew', '/api/%69deas/list/top',
      '/api/ideas/desk/ai/explain?idea_id=E1']) expect((await middleware(request(path, VIEWER))).status, path).toBe(403);
  });

  it('leaves the owner (listed login and this PC) unchanged', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const who of [{ login: OWNER }, { host: '127.0.0.1:4000' }]) {
      for (const path of [...REFUSED, ...IDEA_READS]) {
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
    for (const path of ENCODED) {
      const response = await middleware(request(path, VIEWER));
      expect(response.status, path).toBe(403);
      expect(await response.json(), path).toEqual({ detail: PRIVATE_LINE, private: true });
    }
    expect((await middleware(request(MALFORMED, VIEWER))).status).toBe(403);
  });

  it('passes the ops and market data reads to a tester (with the owner mark) and a viewer (without it)', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of ['/api/ideas/list/status', '/api/ideas/list/stock-profiles', '/api/ideas/list/why-quiet',
      '/api/ideas/backtest/view/families', '/api/ideas/operations/board', '/api/ideas/market/indices',
      '/api/broker/zerodha/chart/view', '/api/broker/zerodha/prices/stream', '/api/broker/news', '/api/market-data/status']) {
      expect(privateReadRefused(new URL(path, 'https://x').pathname), path).toBe(false);
      const response = await middleware(request(path, TESTER));
      expect(response.status, path).toBe(200);
      // the mark goes only on a proxied service read (market-data's relay is a web handler)
      expect(response.headers.get('x-middleware-request-x-marketmind-owner-read'), path).toBe(path.startsWith('/api/market-data/') ? null : '1');
      const viewer = await middleware(request(path, VIEWER));
      expect(viewer.status, path).toBe(200);
      expect(viewer.headers.get('x-middleware-request-x-marketmind-owner-read'), path).toBe(null);   // no owner mark
    }
  });
});
