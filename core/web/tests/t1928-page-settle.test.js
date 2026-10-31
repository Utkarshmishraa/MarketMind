// T-1928 (live 25 Oct: Desk 5.1 s, Dev board 6.1 s, Backtest 7.9 s "to finish" while every read took < 0.5 s). Root
// cause: lib/page-timing.js busyEnd let the FIRST read of a view join the loading period however late it started, and
// the reads the shared data hub answered (another tab's fetch, a kept answer) were not seen at all; so in a tab whose
// data came from the hub, the first shell poll or click seconds later was timed as loading. Now the busy period begins
// at the view's start and hub answers, chunks and long tasks count. Genuinely serial or late-after-busy reads still
// measure slow. Fake timers, fake channel, SIMULATED payloads only.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {busyEnd, pendingPaths} from '../lib/page-timing';
import {loadingReads} from '../lib/poll-repeat.cjs';
import {createDataHub, BEAT_MS, JOIN_MS} from '../lib/data-hub';

const Q = 1000;   // capture.settleQuietMs
const at = (start, end) => ({start, end});

describe('the busy period of a view', () => {
  it('a poll seconds after a view whose data came from the hub is not loading (old code: 5021 ms)', () => {
    expect(busyEnd([at(5000, 5021)], 0, Q)).toBeNull();
    expect(busyEnd([at(20, 25), at(30, 41), at(5000, 5021)], 0, Q)).toBe(41);
    expect(busyEnd([at(10_000 + 5348, 10_000 + 5374)], 10_000, Q)).toBeNull();   // a route view: Desk premarket-plan
  });

  it('genuinely serial reads still measure slow', () => {
    expect(busyEnd([at(0, 300), at(1100, 1500), at(2300, 2600), at(3400, 3900)], 0, Q)).toBe(3900);
  });

  it('a read after a long render or a slow chunk still counts', () => {
    expect(busyEnd([at(0, 300), at(300, 2000) /* long task */, at(2500, 2700)], 0, Q)).toBe(2700);
    expect(busyEnd([at(0, 2400) /* chunk */, at(2600, 4800)], 0, Q)).toBe(4800);
    expect(busyEnd([at(900, 6200)], 0, Q)).toBe(6200);   // one slow read that starts in time
  });

  it('only a read started inside the busy period keeps the view loading', () => {
    const rows = [{start: 200, path: '/api/a'}, {start: 6000, path: '/api/poll'}, {start: -5, path: '/api/before'}];
    expect(pendingPaths(rows, 0, 300, Q)).toEqual(['/api/a']);
    expect(pendingPaths(rows, 0, null, Q)).toEqual(['/api/a']);
    expect(pendingPaths([{start: 6000, path: '/api/poll'}], 0, null, Q)).toEqual([]);
  });
});

// T-1928 (live 29 Oct: Trades 6.5-11.6 s to finish, slowest read 290 ms): the open positions' live prices are read every
// 1 s, so each repeat started inside the 1 s quiet gap of the last answer and the view "loaded" until a timer slipped.
describe('a path polling again after its first answer is not loading', () => {
  const read = (path, start, end) => ({path, start, end});
  const prices = Array.from({length: 30}, (_, i) => read('/mia-backend/tracker/api/tracker/personal/prices', 600 + i * 1000, 615 + i * 1000));
  const page = [read('/mia-backend/tracker/api/tracker/personal/positions', 20, 290), ...prices,
    read('/mia-backend/server/broker/kite/positions', 30, 250)];
  it('a 1 s poll settles at its first answer (old code: the last of 30 answers, 29 615 ms)', () => {
    expect(busyEnd(page, 0, Q)).toBe(29_615);   // what the beacon measured before (every read joined)
    expect(busyEnd(loadingReads(page), 0, Q)).toBe(615);
  });
  it('a second read of one path started before its first answer still loads; other paths are untouched', () => {
    const dup = [read('/api/history', 100, 700), read('/api/history', 696, 1300)];
    expect(loadingReads(dup)).toEqual(dup);
    const serial = [read('/api/a', 0, 300), read('/api/b', 1100, 1500), read('/api/c', 2300, 2600)];
    expect(busyEnd(loadingReads(serial), 0, Q)).toBe(2600);
  });
});

function bus() {
  const members = new Set();
  class FakeChannel {
    constructor() { this.onmessage = null; this.closed = false; members.add(this); }
    postMessage(data) {
      const copy = structuredClone(data);
      for (const m of members) if (m !== this && !m.closed) queueMicrotask(() => m.onmessage && m.onmessage({data: copy}));
    }
    close() { this.closed = true; members.delete(this); }
  }
  return FakeChannel;
}
const doc = () => ({visibilityState: 'visible', addEventListener() {}, removeEventListener() {}});
let fetches = 0;
const okFetch = async () => { fetches += 1; return new Response(JSON.stringify({n: fetches}), {headers: {'content-type': 'application/json'}}); };
const hubOf = (Channel, startedAt) => {
  vi.setSystemTime(startedAt);
  return createDataHub({fetch: okFetch, BroadcastChannel: Channel, document: doc(), setTimeout, clearTimeout, setInterval,
    clearInterval, id: `tab-${startedAt}`});
};
afterEach(() => { vi.useRealTimers(); fetches = 0; });

describe('the hub tells the beacon about answers it served without a request', () => {
  it('a kept answer and a broadcast answer are reported; the tab\'s own fetch is not', async () => {
    vi.useFakeTimers({now: 1_000_000});
    const Channel = bus();
    const leader = hubOf(Channel, 1_000_000), follower = hubOf(Channel, 1_000_010);
    await vi.advanceTimersByTimeAsync(JOIN_MS + BEAT_MS);
    expect([leader.isLeader(), follower.isLeader()]).toEqual([true, false]);
    const seen = {leader: [], follower: []};
    leader.onServed((key, from, to) => seen.leader.push([key, to - from]));
    follower.onServed((key, from, to) => seen.follower.push([key, to - from >= 0]));
    const URL = '/mia-backend/orchestrator/api/orchestrator/monitor?mode=live';
    await leader.read(URL, {maxAgeMs: 10_000});                 // the leader's own request
    expect(seen.leader).toEqual([]);
    await leader.read(URL, {maxAgeMs: 10_000});                 // a kept answer
    expect(seen.leader).toEqual([['/api/orchestrator/monitor?mode=live', 0]]);
    await vi.advanceTimersByTimeAsync(11_000);
    const answer = follower.read(URL, {maxAgeMs: 5_000});       // the leader fetches and broadcasts
    await vi.advanceTimersByTimeAsync(10);
    await answer;
    expect(seen.follower).toEqual([['/api/orchestrator/monitor?mode=live', true]]);
    expect(fetches).toBe(2);
    leader.close(); follower.close();
  });
});
