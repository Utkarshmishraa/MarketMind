import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {environmentManager, focusManager, QueryClient, QueryObserver} from '@tanstack/react-query';
import {publishShellSession} from '../lib/shell-session';
import {INSIGHT_QUERIES, OPTIONS_POLL_MS} from '../hooks/useMarketInsight';

// T-4000 (live 17 Nov 2026: one Option chain tab made about 770 reads in 12 minutes): the rule decision of NIFTY Next 50
// and SENSEX 50 answered 404 "Not tracked for this index" on every poll, and the always-open confluence table, option
// chart strikes and Price vs OI polled every 5 s. Fails on the old code: a not-tracked read was polled again every
// period, and the confluence and option chart reads polled at 5 s. Mocked fetch, fake clock, in-session answer.
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status, headers: {'content-type': 'application/json'}});
let clock = Date.parse('2026-11-17T05:00:00Z');
let client: QueryClient;
let fetchMock: ReturnType<typeof vi.fn>;
const unsubs: Array<() => void> = [];
const LIVE = {mode: 'LIVE', label: 'In session', session: 'ACTIVE', trading_day: true, closes_in_seconds: 3600};

const watch = (options: object) => { const o = new QueryObserver(client, options as never); unsubs.push(o.subscribe(() => {})); return o; };
const calls = (part: string) => fetchMock.mock.calls.filter(([url]) => String(url).includes(part)).length;

beforeEach(() => {
  clock += 600_000;
  vi.useFakeTimers({now: clock});
  fetchMock = vi.fn(async (url: string) => (String(url).includes('NIFTYNXT50')
    ? json({detail: 'Not tracked for this index'}, 404) : json({ok: true})));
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

describe('Option chain reads: one read per endpoint per refresh, none for an index that is not tracked', () => {
  it('a "Not tracked for this index" answer is read once and never polled again; a tracked index keeps its poll', async () => {
    watch(INSIGHT_QUERIES.decision('NIFTYNXT50', true));
    watch(INSIGHT_QUERIES.decision('BANKNIFTY', true));
    await vi.advanceTimersByTimeAsync(10);
    await vi.advanceTimersByTimeAsync(4 * OPTIONS_POLL_MS);
    expect(calls('/decision/NIFTYNXT50')).toBe(1);
    expect(calls('/decision/BANKNIFTY')).toBeGreaterThanOrEqual(5);
  });

  it('the always-open tables and charts poll at the page cadence, not every 5 s', async () => {
    watch(INSIGHT_QUERIES.confluence('NIFTY', 10));
    watch(INSIGHT_QUERIES.activeStrikes('NIFTY'));
    await vi.advanceTimersByTimeAsync(10);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(calls('/confluence')).toBeLessThanOrEqual(1 + 60_000 / OPTIONS_POLL_MS);
    expect(calls('/active-strikes')).toBeLessThanOrEqual(1 + 60_000 / OPTIONS_POLL_MS);
  });
});
