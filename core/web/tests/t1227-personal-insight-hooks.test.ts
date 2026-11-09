import {afterEach, beforeEach, describe, expect, it, onTestFinished, vi} from 'vitest';
import {environmentManager, focusManager, QueryClient, QueryObserver} from '@tanstack/react-query';
import {datasetKey, datasetQuery, QUERY_KEYS, pollState} from '../hooks/query-core';
import {publishShellSession} from '../lib/shell-session';
import {INSIGHT_QUERIES} from '../hooks/useMarketInsight';
import {insightScreenModel} from '../components/market-insight/screen-model.js';
// @ts-expect-error JSX fixtures module (untyped)
import {SCREEN_DATA} from './market-insight-screen-fixtures.jsx';

// T-1227: Personal trades and Market insight read only through React Query hooks (one key per endpoint) and map the
// answers in pure mappers. Fixture bodies only; fetch is mocked; fake clock.
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status, headers: {'content-type': 'application/json'}});
let clock = Date.parse('2026-10-22T04:00:00Z');
let client: QueryClient;
let fetchMock: ReturnType<typeof vi.fn>;
let answers: Record<string, unknown[]>;
const unsubs: Array<() => void> = [];

function watch(options: object) {
  const observer = new QueryObserver(client, options as never);
  unsubs.push(observer.subscribe(() => {}));
  return observer;
}
const calls = (part: string) => fetchMock.mock.calls.filter(([url]) => String(url).includes(part)).length;

beforeEach(() => {
  clock += 600_000;   // past the read transport's 15 s response cache of the previous test
  vi.useFakeTimers({now: clock});
  answers = {};
  fetchMock = vi.fn(async (url: string) => {
    const key = Object.keys(answers).find((k) => String(url).includes(k));
    const queue = key ? answers[key] : [];
    const next = queue.length > 1 ? queue.shift() : queue[0];
    return next instanceof Response ? next : json(next ?? {});
  });
  vi.stubGlobal('fetch', fetchMock);
  client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  focusManager.setFocused(undefined);
  environmentManager.setIsServer(() => false);
});

afterEach(() => {
  unsubs.splice(0).forEach((u) => u());
  client.clear();
  focusManager.setFocused(undefined);
  vi.unstubAllGlobals();
  environmentManager.setIsServer(() => typeof window === 'undefined');
  vi.useRealTimers();
});


describe('Market insight hooks', () => {
  it('T-1139: an empty OI refresh keeps the same symbol\'s last strikes; another symbol starts empty (T-1145)', async () => {
    answers['/oi/analytics/NIFTY'] = [{strike_comparison: [{strike: 25000}]}, {strike_comparison: []}];
    answers['/oi/analytics/BANKNIFTY'] = [{strike_comparison: []}];
    const o = watch(INSIGHT_QUERIES.oi('NIFTY'));
    await vi.advanceTimersByTimeAsync(10);
    await vi.advanceTimersByTimeAsync(15_000);   // T-1402: OPTIONS_POLL_MS (one read per 15 s, the shell's in-session cadence)
    expect(calls('/oi/analytics/NIFTY')).toBe(2);
    expect(o.getCurrentResult().data).toMatchObject({strike_comparison: [{strike: 25000}], refresh_gap: 'strike_comparison came back empty: last values kept'});
    const other = watch(INSIGHT_QUERIES.oi('BANKNIFTY'));
    await vi.advanceTimersByTimeAsync(10);
    expect(other.getCurrentResult().data).toEqual({strike_comparison: []});    expect(INSIGHT_QUERIES.oi('NIFTY').gcTime).toBe(0);   // going back to an index reads it afresh (no old answer shown)
  });
  it('one key per endpoint: the screen and a drawer share one ATM read; a closed drawer reads nothing', async () => {
    answers['/signals/atm-signals'] = [{data: []}];
    watch(INSIGHT_QUERIES.atm());
    watch(INSIGHT_QUERIES.atm());
    watch(INSIGHT_QUERIES.chain('NIFTY', false));
    await vi.advanceTimersByTimeAsync(10);
    expect(calls('/signals/atm-signals')).toBe(1);
    expect(calls('/option-chain/')).toBe(0);
  });
  it('a dates list loads once (no poll)', async () => {
    answers['/smart-oi/dates/NIFTY'] = [{dates: ['2026-10-21']}];
    watch(INSIGHT_QUERIES.smartOiDates('NIFTY'));
    await vi.advanceTimersByTimeAsync(60_000);
    expect(calls('/smart-oi/dates/NIFTY')).toBe(1);
  });
});

describe('page mappers', () => {
  const now = Date.parse('2026-10-08T05:00:00Z');
  it('Insight: the screen facts come from the fixture payloads (session date, ΔOI baseline, lot size, source)', () => {
    const m = insightScreenModel({data: SCREEN_DATA, symbol: 'NIFTY', testStatus: null});
    expect(m.sess.current_date_ist).toBe('2026-10-07');
    expect(m.baselineText).toMatch(/previous session|last session/);
    expect(m.demoView.show).toBe(true);
    // T-1402: the page's source is its own OI read (the index feed belongs to the shell's Market panel)
    const demo = insightScreenModel({data: {...SCREEN_DATA, oi: {data: {...(SCREEN_DATA.oi?.data || {}), source: 'DEMO'}}}, symbol: 'NIFTY', testStatus: null});
    expect(demo.demoView.show).toBe(false);
  });
});
