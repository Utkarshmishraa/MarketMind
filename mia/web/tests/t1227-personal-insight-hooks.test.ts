import {afterEach, beforeEach, describe, expect, it, onTestFinished, vi} from 'vitest';
import {environmentManager, focusManager, QueryClient, QueryObserver} from '@tanstack/react-query';
import {datasetKey, datasetQuery, QUERY_KEYS, pollState} from '../hooks/query-core';
import {publishShellSession} from '../lib/shell-session';
import {kitePositionsQuery, personalTradesQuery, rangeProblem} from '../hooks/usePersonalTrades';
import {INSIGHT_QUERIES} from '../hooks/useMarketInsight';
import {personalLanes, personalPositions, personalScreen} from '../components/personal/page-model.js';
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

describe('Personal trades hooks', () => {
  it('positions poll 15 s while the session is open (G10 lead decision: the load as before) and every read reaches the Tracker', async () => {
    answers['/personal/positions'] = [{items: [], sync: {market: 'OPEN'}}];
    publishShellSession({mode: 'LIVE'});   // in session per the shell's one session/mode answer (time-awareness G10)
    onTestFinished(() => publishShellSession(null));
    watch(datasetQuery('personalPositions'));
    await vi.advanceTimersByTimeAsync(10);
    expect(calls('/personal/positions?status=all')).toBe(1);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(calls('/personal/positions?status=all')).toBe(1);   // not every 5 s any more
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls('/personal/positions?status=all')).toBe(2);   // at 15 s: reached the Tracker, not the 15 s GET cache
  });
  it('a failed refresh keeps the last rows and reports the Tracker reason', async () => {
    answers['/personal/positions'] = [{items: [{id: 'p1', status: 'CLOSED', quantity: 0}], sync: {market: 'CLOSED'}}, json({detail: 'Tracker busy'}, 503)];
    const o = watch(datasetQuery('personalPositions'));
    await vi.advanceTimersByTimeAsync(10);
    await vi.advanceTimersByTimeAsync(15_000);
    const state = pollState(o.getCurrentResult() as never);
    expect(state.error).toBe('Tracker busy');
    expect(state.data).toMatchObject({items: [{id: 'p1'}]});
    expect(state.loading).toBe(false);
  });
  it('"From" after "To" reads nothing and says why; risk-day and Kite positions have one key each', () => {
    expect(rangeProblem({from: '2026-10-09', to: '2026-10-01'})).toBe('"From" must be on or before "To".');
    expect(personalTradesQuery({from: '2026-10-09', to: '2026-10-01'}, true).enabled).toBe(false);
    expect(datasetQuery('riskDay').queryKey).toEqual(datasetKey('riskDay'));
    expect(kitePositionsQuery().queryKey).toEqual(QUERY_KEYS.kitePositions);
  });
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
  it('Personal: a DEMO body is withheld with the reason; the errors name the source', () => {
    const base = personalPositions({positions: {data: {mode: 'DEMO', items: [{id: 'x'}]}}, live: {data: null}, testStatus: null});
    expect(base.posData).toBe(null);
    const screen = personalScreen({base, positions: {error: ''}, live: {data: null}, riskDay: {data: null, error: ''}, kitePositions: {data: null},
      trades: {data: null, error: '"From" must be on or before "To".'}, config: null, now});
    expect(screen.errors.positions).toMatch(/simulated data/);
    expect(screen.errors.trades).toBe('"From" must be on or before "To".');
    expect(screen.kite).toBe(null);
  });
  it('Personal: live prices merge into the open row and the lanes come from the Tracker rows', () => {
    const positions = {data: {items: [{id: 'p1', status: 'OPEN', quantity: 65, ltp: 100, opened_at: '2026-10-08T04:00:00Z'}], sync: {market: 'OPEN'}}};
    const base = personalPositions({positions, live: {data: {items: [{id: 'p1', ltp: 101.5, source: 'KITE_WS_TICK'}]}}, testStatus: null});
    expect(base.posData.items[0]).toMatchObject({ltp: 101.5, price_source: 'KITE_WS_TICK'});
    expect(personalLanes({posData: base.posData, trades: null, now}).open.map((r: {id: string}) => r.id)).toEqual(['p1']);
  });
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
