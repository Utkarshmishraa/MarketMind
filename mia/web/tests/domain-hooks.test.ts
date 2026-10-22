import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {environmentManager, focusManager, QueryClient, QueryObserver} from '@tanstack/react-query';
import {systemStatusQuery, SYSTEM_STATUS_POLL_MS} from '../hooks/useSystemStatus';
import {opsBoardQuery} from '../hooks/useOpsBoard';
import {newsQuery} from '../hooks/useNews';
import {QUERY_KEYS} from '../hooks/query-core';

// T-1214: the domain hooks' query options, driven through QueryObserver (what useQuery uses per component).
// Fixture bodies only; fetch is mocked; fake clock.
const STATUS = {schema: 'mm.system_status.v1', overall: 'DEGRADED', alarms: [], unavailable_sources: ['kite'], market_session: 'CLOSED',
  market_open: false, computed_at: '2026-10-22T04:00:00Z', served_at: '2026-10-22T04:00:01Z', cache_ttl_seconds: 5, cache_age_seconds: 1,
  refreshing: false, read_only: true, sources: {kite: {status: 'UNAVAILABLE', observed_at: null, age_seconds: null, reason: 'no evidence'}}};

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status, headers: {'content-type': 'application/json'}});
let fetchMock: ReturnType<typeof vi.fn>;
let clock = Date.parse('2026-10-22T04:00:00Z');
let client: QueryClient;
const unsubs: Array<() => void> = [];

function watch<T>(options: object) {
  const observer = new QueryObserver<unknown, Error, T>(client, options as never);
  const seen: T[] = [];
  unsubs.push(observer.subscribe((r) => { if (r.data !== undefined) seen.push(r.data as T); }));
  return {observer, seen};
}

beforeEach(() => {
  // Each test starts ten minutes later, so the read transport's 15 s response cache from the previous test has lapsed.
  clock += 600_000;
  vi.useFakeTimers({now: clock});
  fetchMock = vi.fn(async (url: string) => (String(url).includes('/api/news') ? json({items: [{id: 'n1', title: 'SIMULATED story'}]}) : String(url).includes('/api/operations/board')
    ? json({schema: 'mm.operations_board.v1', computed_at: 'x', read_only: true, cache_age_seconds: 1, header: {overall: 'OK', degrading: []},
      cards: [], ai: {state: 'UNAVAILABLE', message: 'AI off', helped: {state: 'UNAVAILABLE', by_task: []}}})
    : json(STATUS)));
  vi.stubGlobal('fetch', fetchMock);
  client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  focusManager.setFocused(undefined);
  // Node has no window, so React Query would treat this as a server and start no poll at all: run as the browser.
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

describe('domain hooks (React Query)', () => {
  it('one key = one request: two components on system status share one fetch and one cache entry', async () => {
    const a = watch(systemStatusQuery());
    const b = watch(systemStatusQuery((s) => s.overall));
    await vi.advanceTimersByTimeAsync(10);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/api\/system\/status$/);
    expect(client.getQueryCache().findAll({queryKey: QUERY_KEYS.systemStatus})).toHaveLength(1);
    expect(a.observer.getCurrentResult().data).toMatchObject({overall: 'DEGRADED'});
    expect(b.observer.getCurrentResult().data).toBe('DEGRADED');   // select hands over only the slice
  });

  it('the poll pauses while the tab is hidden and resumes when it is visible', async () => {
    watch(systemStatusQuery());
    await vi.advanceTimersByTimeAsync(10);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(SYSTEM_STATUS_POLL_MS);   // visible: the poll reads
    expect(fetchMock).toHaveBeenCalledTimes(2);
    focusManager.setFocused(false);                       // document hidden
    await vi.advanceTimersByTimeAsync(SYSTEM_STATUS_POLL_MS * 4);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    focusManager.setFocused(true);                        // visible again: no focus refetch, the next tick reads
    await vi.advanceTimersByTimeAsync(10);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(SYSTEM_STATUS_POLL_MS);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('an unknown schema or an HTTP error is an error, never a green status', async () => {
    fetchMock.mockImplementationOnce(async () => json({overall: 'OK'}));
    const {observer} = watch(systemStatusQuery());
    await vi.advanceTimersByTimeAsync(10);
    expect(observer.getCurrentResult().status).toBe('error');
    expect(observer.getCurrentResult().data).toBeUndefined();
    await vi.advanceTimersByTimeAsync(20_000);
    fetchMock.mockImplementationOnce(async () => json({detail: 'board not ready'}, 503));
    const board = watch(opsBoardQuery());
    await vi.advanceTimersByTimeAsync(10);
    expect(board.observer.getCurrentResult().error?.message).toBe('board not ready');
    // one failed read is an error at once (no retry delay): the footer pill and System never wait on "loading"
    // (the app's QueryClient retries once by default; this test client never does, so check the option itself)
    expect(opsBoardQuery().retry).toBe(false);
  });

  it('ops board: one key, typed AI section slice, Orchestrator URL', async () => {
    const ai = watch(opsBoardQuery((b) => b.ai));
    watch(opsBoardQuery());
    await vi.advanceTimersByTimeAsync(10);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/api\/operations\/board$/);
    expect(ai.observer.getCurrentResult().data).toMatchObject({state: 'UNAVAILABLE', message: 'AI off'});
  });

  it('news: the same parameters share one key; other parameters get their own', async () => {
    expect(newsQuery({windowHours: 24}).queryKey).toEqual(newsQuery({windowHours: 24}).queryKey);
    expect(newsQuery({windowHours: 24}).queryKey).not.toEqual(newsQuery({windowHours: 72}).queryKey);
    watch(newsQuery({windowHours: 24}));
    watch(newsQuery({windowHours: 24}, (b) => b.items.length));
    await vi.advanceTimersByTimeAsync(10);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toContain('window_hours=24');
    expect(String(fetchMock.mock.calls[0][0])).toContain('refresh=false');
  });
});
