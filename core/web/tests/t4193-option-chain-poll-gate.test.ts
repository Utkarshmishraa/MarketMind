import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {environmentManager, focusManager, QueryClient, QueryObserver} from '@tanstack/react-query';
import {publishShellSession} from '../lib/shell-session';
import {INSIGHT_QUERIES, OPTIONS_POLL_MS, gatePolling} from '../hooks/useMarketInsight';

// T-4193 (live 19 Nov 2026: one Option chain tab read about 99 times a minute, 121 market-data reads in 122 s, more than
// the 64 a minute before the T-4000 fix): the always-open tables, charts and tools at the foot of the page each polled
// their own reads whether anyone could see them. A read under a section that is off screen now keeps its last answer and
// does not poll (components/market-insight/lib/poll-gate); the cards at the top and the 15 s cadence of T-4000 stay.
// Fails on the old code: gatePolling did not exist and every read polled. Mocked fetch, fake clock, in-session answer.
const json = (body: unknown) => new Response(JSON.stringify(body), {status: 200, headers: {'content-type': 'application/json'}});
let clock = Date.parse('2026-11-19T05:30:00Z');
let client: QueryClient;
let fetchMock: ReturnType<typeof vi.fn>;
const unsubs: Array<() => void> = [];
const LIVE = {mode: 'LIVE', label: 'In session', session: 'ACTIVE', trading_day: true, closes_in_seconds: 3600};
const watch = (options: object) => { const o = new QueryObserver(client, options as never); unsubs.push(o.subscribe(() => {})); return o; };

// every read the foot of the page makes: the confluence table, the option chart strikes, Price vs OI, the build-up lab
const FOOT = () => [INSIGHT_QUERIES.confluence('NIFTY', 2), INSIGHT_QUERIES.activeStrikes('NIFTY'),
  INSIGHT_QUERIES.priceVsOi('NIFTY', null, null, 1, OPTIONS_POLL_MS), INSIGHT_QUERIES.buildupStrikes('NIFTY', 5, true),
  INSIGHT_QUERIES.buildupTimeline('NIFTY', 5, null, OPTIONS_POLL_MS), INSIGHT_QUERIES.smartOiTrend('NIFTY', 5, null, 'ALL', OPTIONS_POLL_MS)];

beforeEach(() => {
  clock += 600_000;
  vi.useFakeTimers({now: clock});
  fetchMock = vi.fn(async () => json({ok: true}));
  vi.stubGlobal('fetch', fetchMock);
  client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  focusManager.setFocused(undefined);
  environmentManager.setIsServer(() => false);
  publishShellSession(LIVE);
});

afterEach(() => {
  unsubs.splice(0).forEach(u => u());
  client.clear();
  publishShellSession(null);
  vi.unstubAllGlobals();
  environmentManager.setIsServer(() => typeof window === 'undefined');
  vi.useRealTimers();
});

describe('Option chain: the foot of the page polls only while it is on screen', () => {
  it('off screen: each read is made once and then waits; on screen the same reads poll at the page cadence', async () => {
    FOOT().forEach(q => watch(gatePolling(q, false)));
    await vi.advanceTimersByTimeAsync(10);
    const first = fetchMock.mock.calls.length;
    expect(first).toBe(FOOT().length);
    await vi.advanceTimersByTimeAsync(120_000);
    expect(fetchMock.mock.calls.length).toBe(first);          // old code: one read per endpoint every period, off screen too
    unsubs.splice(0).forEach(u => u());
    client.clear();

    FOOT().forEach(q => watch(gatePolling(q, true)));
    await vi.advanceTimersByTimeAsync(10);
    const before = fetchMock.mock.calls.length;
    await vi.advanceTimersByTimeAsync(60_000);
    const polled = fetchMock.mock.calls.length - before;
    expect(polled).toBeGreaterThanOrEqual(FOOT().length * 3);
    expect(polled).toBeLessThanOrEqual(FOOT().length * 6);   // the build-up lab polls every 10 s
  });

  it('an allowed read is the same options object (nothing else changes); a gated one is never polled by focus either', () => {
    const q = INSIGHT_QUERIES.confluence('NIFTY', 2);
    expect(gatePolling(q, true)).toBe(q);
    const gated = gatePolling(q, false);
    expect(gated.refetchInterval).toBe(false);
    expect(gated.refetchOnWindowFocus).toBe(false);
    expect(gated.queryKey).toEqual(q.queryKey);
  });
});
