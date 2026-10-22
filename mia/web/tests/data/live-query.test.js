import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {environmentManager, focusManager, QueryClient, QueryObserver} from '@tanstack/react-query';
import {liveQueryOptions} from '../../lib/use-live-query';

let client, fetcher;
const stops = [];
const watch = (options = {}) => {
  const observer = new QueryObserver(client, liveQueryOptions({key: ['fixture', '/quotes'], url: '/quotes', intervalMs: 5000, ...options}));
  stops.push(observer.subscribe(() => {}));
  return observer;
};
beforeEach(() => {
  vi.useFakeTimers({now: new Date('2026-10-23T04:30:00Z')});
  environmentManager.setIsServer(() => false);
  vi.stubGlobal('document', {hidden: false, visibilityState: 'visible'});
  focusManager.setFocused(true);
  client = new QueryClient();
  client.mount();
  fetcher = vi.fn(async () => new Response(JSON.stringify({price: 101, rows: [{symbol: 'SIMULATED'}]})));
  vi.stubGlobal('fetch', fetcher);
});
afterEach(() => {
  stops.splice(0).forEach(stop => stop());
  client.unmount(); client.clear();
  focusManager.setFocused(undefined);
  environmentManager.setIsServer(() => typeof window === 'undefined');
  vi.unstubAllGlobals(); vi.useRealTimers();
});

it('two consumers share one request on mount and each of two intervals', async () => {
  watch(); watch();
  await vi.advanceTimersByTimeAsync(1);
  expect(fetcher).toHaveBeenCalledTimes(1);
  for (let i = 2; i <= 3; i++) {
    await vi.advanceTimersByTimeAsync(5000);
    expect(fetcher).toHaveBeenCalledTimes(i);
  }
});
it('a hidden document makes zero reads until visible again', async () => {
  watch();
  await vi.advanceTimersByTimeAsync(1);
  document.hidden = true; document.visibilityState = 'hidden'; focusManager.setFocused(false);
  await vi.advanceTimersByTimeAsync(15000);
  expect(fetcher).toHaveBeenCalledTimes(1);
  document.hidden = false; document.visibilityState = 'visible'; focusManager.setFocused(true);
  await vi.advanceTimersByTimeAsync(1);
  expect(fetcher).toHaveBeenCalledTimes(2);
});
it('unchanged JSON preserves the data reference and advances the successful-read stamp', async () => {
  const observer = watch();
  await vi.advanceTimersByTimeAsync(1);
  const first = observer.getCurrentResult();
  await vi.advanceTimersByTimeAsync(5000);
  expect(observer.getCurrentResult().data).toBe(first.data);
  expect(observer.getCurrentResult().dataUpdatedAt).toBeGreaterThan(first.dataUpdatedAt);
});
it('an HTTP failure keeps the last good data and timestamp and exposes the reason', async () => {
  const observer = watch();
  await vi.advanceTimersByTimeAsync(1);
  const first = observer.getCurrentResult();
  fetcher.mockResolvedValue(new Response(JSON.stringify({detail: 'fixture unavailable'}), {status: 503}));
  await vi.advanceTimersByTimeAsync(5000);
  const failed = observer.getCurrentResult();
  expect(failed.data).toBe(first.data);
  expect(failed.dataUpdatedAt).toBe(first.dataUpdatedAt);
  expect(failed.error.message).toBe('fixture unavailable');
  expect(fetcher).toHaveBeenCalledTimes(2);
});
it('changing a key never borrows another symbol, and disabled reads do not fetch', async () => {
  const observer = watch();
  await vi.advanceTimersByTimeAsync(1);
  observer.setOptions(liveQueryOptions({key: ['OTHER'], url: '/other', enabled: false}));
  expect(observer.getCurrentResult().data).toBeUndefined();
  await vi.advanceTimersByTimeAsync(10000);
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('returning after a failed symbol does not resurrect an evicted successful symbol as placeholder data', async () => {
  const observer = watch({key: ['NIFTY'], gcTime: 0});
  await vi.advanceTimersByTimeAsync(1);
  expect(observer.getCurrentResult().data).toEqual({price: 101, rows: [{symbol: 'SIMULATED'}]});
  observer.setOptions(liveQueryOptions({key: ['NO-OI'], gcTime: 0,
    queryFn: async () => { throw new Error('no OI for this symbol'); }}));
  await vi.advanceTimersByTimeAsync(1);
  expect(client.getQueryData(['NIFTY'])).toBeUndefined();
  expect(observer.getCurrentResult().error.message).toBe('no OI for this symbol');
  let answer;
  observer.setOptions(liveQueryOptions({key: ['NIFTY'], gcTime: 0,
    queryFn: () => new Promise(resolve => { answer = resolve; })}));
  expect(observer.getCurrentResult().data, 'the returning symbol starts loading, not with evicted data').toBeUndefined();
  expect(observer.getCurrentResult().isLoading).toBe(true);
  answer({price: 102});
  await vi.advanceTimersByTimeAsync(1);
  expect(observer.getCurrentResult().data).toEqual({price: 102});
});
