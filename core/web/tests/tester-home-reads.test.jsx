// Owner 16 Nov 2026 (tester report: Home showed no list for today's or the next session): a tester (a Tailscale login that
// is not the owner's) gets every read Home makes, the idea list, Next up, the pre-market plan with the next session's
// watchlist and its live prices included, and Home draws those lists for a tester like for the owner. Fails on the old
// code: the front door answered 403 (T-3383 owner-only) and Home dropped the list cards for every non-owner. A viewer
// (no Tailscale login) still gets neither.
// SIMULATED reads, fixed clock; behaviour only, no pixels.
import {afterEach, describe, expect, it} from 'vitest';
import {NextRequest} from 'next/server';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {middleware} from '../middleware.js';
import {buildView, dashboardCards} from '../components/dashboard/Dashboard.jsx';
import {QUERY_KEYS} from '../hooks/query-core';
import {useOwnerTradesAccess} from '../lib/use-shell-status';
import {configContext} from './support/config-context.js';

const TS = 'utkarsh-1.tailfa041a.ts.net';
const OWNER = 'owner@example.com';
const request = (path, login) => {
  const h = new Headers({host: TS, 'sec-fetch-site': 'same-origin', 'x-marketmind-peer': 'local'});
  if (login) h.set('tailscale-user-login', login);
  return new NextRequest(new URL(path, `https://${TS}`), {method: 'GET', headers: h});
};

// every read the Home page makes (components/dashboard/useDashboardData.js, hooks/query-core.ts datasets, KiteAlerts, the
// shell's market strip and risk line)
const HOME_READS = [
  '/home',
  '/api/ideas/monitor?mode=live&view=alerts',          // Trade ideas card and the alert rail
  '/api/ideas/premarket-plan',                          // today's plan, events and the next session's watchlist
  '/api/ideas/premarket-plan/watchlist-live',           // the last list's live prices
  '/api/ideas/next-up',                                 // Next up
  '/api/ideas/list/top?n=10',                           // the top ideas
  '/api/ideas/list?mode=live',                          // the session's idea list
  '/api/ideas/list/status',                             // the research scan status
  '/api/ideas/risk-day',                                // the shell's open-risk line
  '/api/trades/personal/kite-alerts',                   // Your Kite alerts
  '/api/market-data/market/indices',                    // the index levels and market strip
  '/api/market-data/market/stocks?index=NIFTY%2050',    // the company list behind the heatmap and movers
  '/api/broker/news?limit=6',                           // Home's news
  '/api/shell/machine',
];

describe('a tester gets every Home read (old code: 403 on the idea and plan reads)', () => {
  afterEach(() => { delete process.env.MIA_OWNER_TAILSCALE_LOGINS; });
  it('passes each read with the owner-read mark on the proxied ones', async () => {
    process.env.MIA_OWNER_TAILSCALE_LOGINS = OWNER;
    for (const path of HOME_READS) {
      const response = await middleware(request(path, 'friend@example.com'));
      expect(response.status, path).toBe(200);
      if (path.startsWith('/api/ideas/') || path.startsWith('/api/trades/') || path.startsWith('/api/broker/')) {
        expect(response.headers.get('x-middleware-request-x-marketmind-owner-read'), path).toBe('1');
      }
    }
  });
});

function Probe() { return <i data-access={useOwnerTradesAccess()} />; }
const accessOf = (machine) => {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, staleTime: Infinity}}});
  client.setQueryData(QUERY_KEYS.shellMachine, machine);
  try { return renderToStaticMarkup(<QueryClientProvider client={client}><Probe /></QueryClientProvider>).match(/data-access="([^"]+)"/)[1]; }
  finally { client.clear(); }
};

const {schedule, calendar, staleSeconds, rules} = configContext();
const config = {schedule, calendar, staleSeconds, rules};
const D = '2026-10-08';
const ist = (hms) => Date.parse(`${D}T${hms}+05:30`);
const universe = {name: 'NIFTY 50', status: 'OK', error: '', source: 'NSE', items: []};
const PICK = (symbol, side) => ({symbol, close: 100, previous_close: 99, plain: {direction: side === 'PE' ? 'PE, bearish' : 'CE, bullish'},
  live: {state: 'WAITING', at: 'close', triggers: [{level: 101, side}]}});
const LIST = {state: 'UPCOMING', desk_visible: true, label: 'RESEARCH', heading: 'For Fri 9 Oct: 2 picks', target_session: '2026-10-09',
  picks: [PICK('INFY', 'CE'), PICK('PNB', 'PE')]};
const PLAN = {as_of: `${D}T18:00:00+05:30`, calendar: {events_today: []}, tomorrow_watchlist: LIST};
const ui = {selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', research: ''};
const noop = () => {};
const set = {selected: noop, heatMode: noop, moversBasis: noop, research: noop, focus: noop};

describe('Home draws the lists for a tester', () => {
  it('a tester\'s screen is the owner view (old code: private)', () => {
    expect(accessOf({role: 'live', access: 'tester', readOnly: true})).toBe('owner');
    expect(accessOf({role: 'live', access: 'owner', readOnly: false})).toBe('owner');
    expect(accessOf({role: 'live', access: 'viewer', readOnly: true})).toBe('private');
  });
  // Home drops the idea and list cards when the screen is private (Dashboard.jsx: ideasPrivate = access === 'private')
  const cardsFor = (machine) => {
    const view = {...buildView({config, now: ist('18:00:00'), insight: {data: null, error: ''}, universe, catalogue: {rows: []},
      monitor: {data: {events: []}, error: ''}, plan: {data: PLAN, error: ''}, news: {data: null, error: ''}, ui,
      ideasPrivate: accessOf(machine) === 'private'}), sectorOf: () => ''};
    return dashboardCards({view, ui, set, universe, cols: 3, now: ist('18:00:00')});
  };
  it('a tester gets the next session watchlist card with its picks (old code: no list card); a viewer gets none', () => {
    const cards = cardsFor({role: 'live', access: 'tester', readOnly: true});
    const list = cards.find(c => c.id === 'watchlist');
    expect(list, cards.map(c => c.id).join(',')).toBeTruthy();
    expect(cards.some(c => c.id === 'desk')).toBe(true);
    const html = renderToStaticMarkup(<>{list.body}</>);
    for (const symbol of ['INFY', 'PNB']) expect(html).toContain(symbol);
    expect(html).not.toMatch(/owner only|private/i);
    const viewer = cardsFor({role: 'live', access: 'viewer', readOnly: true}).map(c => c.id);
    expect(viewer).not.toContain('watchlist');
    expect(viewer).not.toContain('desk');
  });
});
