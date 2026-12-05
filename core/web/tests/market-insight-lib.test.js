import { afterEach, describe, expect, it, vi } from 'vitest';
import { insightRelayPath } from '../components/market-insight/lib/relay-paths.js';
import { insightApi, insightGet, RELAY } from '../components/market-insight/lib/api.js';
import { DASH, lakhs, oiChangePct, price } from '../components/market-insight/lib/format.js';
import { buildupLabel, dataState, pcrWindowLabel } from '../components/market-insight/lib/labels.js';
import { GET } from '../app/api/market-data/[...path]/route.js';
import { CLOSED, NOW, OI, OPEN } from './market-insight-fixtures.js';
import { previousSessionDay } from '../lib/market-calendar.js';
import * as fixtures from './market-insight-fixtures.js';

// T-387: the native Market Insight page reads only the existing Insight data service, through a read-only relay.
it('keeps the session-day helper private to the fixture module', () => {
  expect(fixtures).not.toHaveProperty('SESSION_DAYS');
});

describe('relay allow-list', () => {
  it('passes every read path the original UI used', () => {
    expect(insightRelayPath(['market', 'indices'])).toBe('/api/market/indices');
    expect(insightRelayPath(['snapshots', 'status'], '?date=2026-10-08')).toBe('/api/snapshots/status?date=2026-10-08');
    expect(insightRelayPath(['oi', 'analytics', 'NIFTY'])).toBe('/api/oi/analytics/NIFTY');
    expect(insightRelayPath(['signals', 'atm-signals'])).toBe('/api/signals/atm-signals');
    expect(insightRelayPath(['confluence', 'BANKNIFTY'], '?range=3')).toBe('/api/confluence/BANKNIFTY?range=3');
    expect(insightRelayPath(['buildup-lab', 'timeline', 'NIFTY'], '?range=5&trade_date=2026-10-06')).toBe('/api/buildup-lab/timeline/NIFTY?range=5&trade_date=2026-10-06');
    expect(insightRelayPath(['tracker', 'dashboard'])).toBeNull();   // T-895: the paper-bot relay is removed with the bot
  });

  it('passes an index whose name has digits (NIFTYNXT50, SENSEX50 never reached market-data before)', () => {
    expect(insightRelayPath(['market', 'option-chain', 'NIFTYNXT50'])).toBe('/api/market/option-chain/NIFTYNXT50');
    expect(insightRelayPath(['confluence', 'SENSEX50'], '?range=2')).toBe('/api/confluence/SENSEX50?range=2');
    expect(insightRelayPath(['oi', 'analytics', '50NIFTY'])).toBeNull();   // still starts with a letter
  });

  it('refuses write paths, unknown paths and traversal', () => {
    expect(insightRelayPath(['tracker', 'toggle'])).toBeNull();
    expect(insightRelayPath(['tracker', 'squareoff', 'T1'])).toBeNull();
    expect(insightRelayPath(['sources'])).toBeNull();
    expect(insightRelayPath(['..', 'health'])).toBeNull();
    expect(insightRelayPath(['market', 'option-chain', 'NIFTY;rm'])).toBeNull();
    expect(insightRelayPath([])).toBeNull();
  });

  it('keeps only known query keys with plain values', () => {
    expect(insightRelayPath(['smart-oi', 'trend', 'NIFTY'], '?interval=5&token=abc&date=2026-10-07&range_mode=<x>'))
      .toBe('/api/smart-oi/trend/NIFTY?interval=5&date=2026-10-07');
  });
});

describe('relay route', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('forwards an allowed GET to the Insight data service without browser headers', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ indices: [], source: 'KITE_LIVE' }) });
    vi.stubGlobal('fetch', fetchMock);
    const res = await GET(new Request('http://localhost/api/market-data/market/indices', { headers: { cookie: 'mia_session=secret' } }),
      { params: { path: ['market', 'indices'] } });
    expect(res.status).toBe(200);
    expect((await res.json()).source).toBe('KITE_LIVE');
    expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8004/api/market/indices');
    expect(JSON.stringify(fetchMock.mock.calls[0][1].headers)).not.toContain('secret');
  });

  it('404s a path outside the allow-list without calling the service', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const res = await GET(new Request('http://localhost/api/market-data/tracker/toggle'), { params: { path: ['tracker', 'toggle'] } });
    expect(res.status).toBe(404);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('labels an unreachable service and passes the service detail on errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('ECONNREFUSED')));
    let res = await GET(new Request('http://localhost/x'), { params: { path: ['market', 'session'] } });
    expect(res.status).toBe(503);   // T-1627: not answering = 503 + Retry-After
    expect(res.headers.get('retry-after')).toBe('5');
    expect(await res.json()).toMatchObject({ detail: expect.stringMatching(/market-data service is not answering .*Retrying in 5 s/), status: 'UNAVAILABLE', provider: 'KITE' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({ detail: 'Kite session expired', status: 'TOKEN_EXPIRED', provider: 'KITE', secret: 'x' }) }));
    res = await GET(new Request('http://localhost/x'), { params: { path: ['oi', 'analytics', 'NIFTY'] } });
    expect(res.status).toBe(503);
    expect(await res.json()).toEqual({ detail: 'Kite session expired', status: 'TOKEN_EXPIRED', provider: 'KITE' });
  });
});

describe('browser fetchers', () => {
  it('call the same-origin relay, never :8004 or a broker, and only GET', async () => {
    const fetchImpl = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ ok: 1 }) });
    await insightApi.confluence('nifty', 3, { fetchImpl });
    await insightApi.smartOiTrend('BANKNIFTY', 5, null, 'ALL', { fetchImpl });
    await insightApi.optionCandles('NIFTY', 25000, 'PE', { fetchImpl });
    const urls = fetchImpl.mock.calls.map(c => c[0]);
    expect(urls).toEqual([`${RELAY}/confluence/NIFTY?range=3`, `${RELAY}/smart-oi/trend/BANKNIFTY?interval=5&range_mode=ALL`,
      `${RELAY}/option-chart/candles/NIFTY?option_type=PE&strike=25000`]);
    for (const [, init] of fetchImpl.mock.calls) expect(init.method).toBeUndefined();
    for (const u of urls) expect(u).not.toMatch(/8004|kite|zerodha/i);
  });

  it('turns a service error into its detail', async () => {
    const fetchImpl = vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({ detail: 'Kite session expired' }) });
    await expect(insightGet('market/indices', null, { fetchImpl })).rejects.toThrow('Kite session expired');
  });
});

describe('formatting and labels', () => {
  it('uses the dashboard schedule walk for the prior session and stops at an uncovered day', () => {
        expect(previousSessionDay('2026-10-12', {days: {
      '2026-10-11': 'WEEKEND', '2026-10-10': 'WEEKEND', '2026-10-09': 'OPEN',
    }})).toBe('2026-10-09');
    expect(previousSessionDay('2026-10-12', {days: {'2026-10-11': 'WEEKEND'}})).toBeNull();
  });

  it('prints a dash for a missing value, never zero', () => {
    expect(price(null)).toBe(DASH);
    expect(lakhs(null)).toBe(DASH);
    expect(lakhs(9500000)).toBe('95.00 L');
    expect(lakhs(-12500000, { sign: true })).toBe('-1.25 Cr');
    expect(oiChangePct(null, 5)).toBeNull();
    expect(oiChangePct(1100, 100)).toBe(10);
  });

  it('shows build-up exactly as the backend classed it', () => {
    expect(buildupLabel('SHORT_BUILDUP').name).toBe('Short buildup');
    expect(buildupLabel(null).name).toBe('Unclassified');
    expect(buildupLabel('WHATEVER').name).toBe('Unclassified');
  });

  it('names every PCR window', () => {
    expect(pcrWindowLabel('ATM+-2')).toBe('ATM ±2 strikes');
    expect(pcrWindowLabel('ATM+-2 strikes')).toBe('ATM ±2 strikes');
    expect(pcrWindowLabel('ALL_RECORDED')).toBe('recorded ATM ±20 window');   // T-392 must-fix 7: never "all"
  });

  it('classifies live, stale, closed, insufficient, not-applicable and unavailable data', () => {
    expect(dataState({ data: OI, session: OPEN, now: Date.parse(OI.timestamp) + 30000 }).kind).toBe('LIVE');
    expect(dataState({ data: OI, session: OPEN, now: Date.parse(OI.timestamp) + 600000 }).kind).toBe('STALE');
    expect(dataState({ data: { ...OI, source: 'KITE_CLOSED' }, session: OPEN, now: NOW }).kind).toBe('STALE');
    // T-1175: a chain whose at-the-money quotes are old is never shown as live, even with a fresh newest quote
    expect(dataState({ data: { ...OI, source: 'KITE_STALE' }, session: OPEN, now: Date.parse(OI.timestamp) + 30000 })).toMatchObject({ kind: 'STALE', label: 'Not live' });
    // T-913: the payload stamp, never the old constant "last 15:30" (F&O trades to 15:40 since 3 Aug 2026)
    expect(dataState({ data: OI, session: CLOSED, now: NOW })).toMatchObject({ kind: 'CLOSED', tone: 'neutral', label: 'closed · as of 10:04', detail: 'Last recorded 7 Oct 2026, 10:04 IST' });
    expect(dataState({ data: OI, error: 'refresh failed after close', session: CLOSED, now: NOW })).toMatchObject({ kind: 'CLOSED', tone: 'neutral', label: 'closed · as of 10:04' });
    expect(dataState({ data: { ...OI, timestamp: null }, session: CLOSED, now: NOW }).label).toBe('closed · last session’s values');
    expect(dataState({ data: OI, error: 'HTTP 502', session: OPEN, now: NOW }).label).toMatch(/refresh failed/);
    expect(dataState({ data: { status: 'INSUFFICIENT_DATA', reason: 'needs >= 2 snapshots' } }).detail).toBe('needs >= 2 snapshots');
    expect(dataState({ data: { status: 'NOT_APPLICABLE', reason: 'no bot' } }).kind).toBe('NOT_APPLICABLE');
    expect(dataState({ error: 'core Insight data service (:8004) unavailable' }).kind).toBe('UNAVAILABLE');
    expect(dataState({ loading: true }).kind).toBe('LOADING');
  });
});
