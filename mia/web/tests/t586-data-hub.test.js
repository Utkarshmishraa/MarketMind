// T-586 follow-up (owner 24 Oct: one poller per browser, not per tab): the tabs of one browser elect ONE leader over a
// BroadcastChannel heartbeat; only the leader fetches, every tab reads the broadcast answer; a visible tab leads before a
// hidden one; the lead moves on when the leader closes; the leader's ONE event stream drops the stale answers in every
// tab and is relayed to the framed Desk. Old code: every tab fetched each poll itself (3 tabs = 3 requests per period)
// and held its own event stream. Fake timers, a fake channel and fake fetch; SIMULATED payloads only.
import {afterEach, describe, expect, it, vi} from 'vitest';
import deskPoll from '../../orchestrator/dashboard/desk-poll.js';
import {createDataHub, canonicalKey, BEAT_MS, JOIN_MS, PEER_TTL_MS} from '../lib/data-hub';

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
function fakeES() {
  const made = [];
  class ES {
    constructor(url) { this.url = url; this.readyState = 0; this.l = {}; made.push(this); }
    addEventListener(t, fn) { (this.l[t] = this.l[t] || []).push(fn); }
    close() { this.readyState = 2; }
    open() { this.readyState = 1; this.onopen && this.onopen({}); }
    emit(t, data) { for (const fn of this.l[t] || []) fn({data, lastEventId: 'e-1'}); }
  }
  return {ES, made};
}
const flush = async () => { for (let i = 0; i < 10; i += 1) await Promise.resolve(); };
let fetches = [];
const okFetch = async (url) => { fetches.push(url); return new Response(JSON.stringify({url, n: fetches.length}), {headers: {'content-type': 'application/json'}}); };
function tab({Channel, ES, visible = true, startedAt, fetch = okFetch}) {
  const doc = {visibilityState: visible ? 'visible' : 'hidden', l: [], addEventListener(n, f) { this.l.push(f); }, removeEventListener() {}};
  vi.setSystemTime(startedAt);
  const hub = createDataHub({fetch, BroadcastChannel: Channel, EventSource: ES, document: doc,
    setTimeout, clearTimeout, setInterval, clearInterval, id: `tab-${startedAt}`});
  return {hub, doc, hide() { doc.visibilityState = 'hidden'; doc.l.forEach(f => f()); }, show() { doc.visibilityState = 'visible'; doc.l.forEach(f => f()); }};
}

afterEach(() => { vi.useRealTimers(); fetches = []; });

describe('one reader per browser', () => {
  it('three tabs polling the same dataset make ONE request per period, and every tab gets the answer', async () => {
    vi.useFakeTimers({now: 1_000_000});
    const Channel = bus(), {ES} = fakeES();
    const tabs = [tab({Channel, ES, startedAt: 1_000_000}), tab({Channel, ES, startedAt: 1_000_010}), tab({Channel, ES, startedAt: 1_000_020})];
    await vi.advanceTimersByTimeAsync(JOIN_MS + BEAT_MS);          // hello / beats: the oldest visible tab leads
    expect(tabs.map(t => t.hub.isLeader())).toEqual([true, false, false]);
    const URL = '/mia-backend/orchestrator/api/orchestrator/monitor?mode=live&view=desk';
    const got = [];
    for (let minute = 0; minute < 4; minute += 1) {                // each tab reads every 15 s, 5 s apart (out of phase)
      for (const [i, t] of tabs.entries()) {
        got.push(await t.hub.read(URL, {maxAgeMs: 12_000}).then(b => [i, b.n]));
        await vi.advanceTimersByTimeAsync(5_000);
      }
    }
    expect(fetches.length).toBe(4, 'one request per 15 s for the three tabs (the old code: 12)');
    expect(new Set(fetches)).toEqual(new Set([URL]));
    expect(got.filter(([i]) => i === 2).map(([, n]) => n)).toEqual([1, 2, 3, 4]);   // the followers read the leader's answers
    tabs.forEach(t => t.hub.close());
  });

  it("the Desk's path and the web's proxy path of one read are the same key", () => {
    expect(canonicalKey('/mia-backend/orchestrator/api/orchestrator/ideas?mode=live')).toBe('/api/orchestrator/ideas?mode=live');
    expect(canonicalKey('http://app.test/api/orchestrator/inbox', 'http://app.test')).toBe('/api/orchestrator/inbox');
    expect(canonicalKey('/mia-backend/tracker/api/tracker/personal/prices')).toBe('/mia-backend/tracker/api/tracker/personal/prices');
  });

  it('a visible tab leads before a hidden one, and the lead moves when the leader closes', async () => {
    vi.useFakeTimers({now: 2_000_000});
    const Channel = bus(), {ES} = fakeES();
    const old = tab({Channel, ES, startedAt: 2_000_000, visible: false});
    const young = tab({Channel, ES, startedAt: 2_000_050});
    const third = tab({Channel, ES, startedAt: 2_000_090});
    await vi.advanceTimersByTimeAsync(JOIN_MS + BEAT_MS);
    expect([old, young, third].map(t => t.hub.isLeader())).toEqual([false, true, false]);   // the hidden oldest does not lead
    young.hide(); await vi.advanceTimersByTimeAsync(BEAT_MS);
    expect(third.hub.isLeader()).toBe(true);
    third.hub.close(); await vi.advanceTimersByTimeAsync(BEAT_MS);   // its 'bye': hand-off without waiting for the timeout
    expect(old.hub.isLeader() || young.hub.isLeader()).toBe(true);
    expect([old, young].filter(t => t.hub.isLeader()).length).toBe(1);
    young.show(); await vi.advanceTimersByTimeAsync(BEAT_MS);
    expect(young.hub.isLeader()).toBe(true);
    young.hub.close(); await vi.advanceTimersByTimeAsync(PEER_TTL_MS);
    expect(old.hub.isLeader()).toBe(true);                          // all hidden: the oldest keeps the stream for alerts
    old.hub.close();
  });

  it('a follower whose leader went silent reads itself', async () => {
    vi.useFakeTimers({now: 3_000_000});
    const Channel = bus(), {ES} = fakeES();
    let leaderFetch = 0;
    const leader = tab({Channel, ES, startedAt: 3_000_000, fetch: () => { leaderFetch += 1; return new Promise(() => {}); }});
    const follower = tab({Channel, ES, startedAt: 3_000_010});
    await vi.advanceTimersByTimeAsync(JOIN_MS + BEAT_MS);
    const pending = follower.hub.read('/api/orchestrator/risk-day', {maxAgeMs: 48_000});
    await vi.advanceTimersByTimeAsync(10_000);
    await expect(pending).resolves.toMatchObject({url: '/api/orchestrator/risk-day'});
    expect(leaderFetch).toBe(1);
    expect(follower.hub.stats().fallbacks).toBe(1);
    leader.hub.close(); follower.hub.close();
  });

  it("the leader's one stream drops the stale answers in every tab and reaches each tab's listeners", async () => {
    vi.useFakeTimers({now: 4_000_000});
    const Channel = bus(), {ES, made} = fakeES();
    const a = tab({Channel, ES, startedAt: 4_000_000}), b = tab({Channel, ES, startedAt: 4_000_010});
    await vi.advanceTimersByTimeAsync(JOIN_MS + BEAT_MS);
    expect(made.length).toBe(1, 'one EventSource for the browser (the old code: one per tab)');
    made[0].open(); await flush();
    expect(b.hub.streamOpen()).toBe(true);
    const MON = '/mia-backend/orchestrator/api/orchestrator/monitor?mode=live&view=alerts';
    await b.hub.read(MON, {maxAgeMs: 12_000});
    await b.hub.read('/api/orchestrator/risk-day', {maxAgeMs: 48_000});
    expect(fetches.length).toBe(2);
    const seen = [];
    b.hub.onEvent((type, ev) => seen.push([type, ev.stale]));
    made[0].emit('change', JSON.stringify({type: 'monitor_changed', ids: ['live:all']}));
    await flush();
    expect(seen).toEqual([['change', ['/api/orchestrator/monitor?mode=live&view=alerts']]]);
    await b.hub.read(MON, {maxAgeMs: 12_000});                      // re-read once for the browser
    await a.hub.read(MON, {maxAgeMs: 12_000});
    await b.hub.read('/api/orchestrator/risk-day', {maxAgeMs: 48_000});   // not named by the event: still the kept answer
    expect(fetches.length).toBe(3);
    a.hub.close(); b.hub.close();
  });

  it('a failed poll is also one answer per period, and the Refresh (dropAll) makes the next read a request', async () => {
    vi.useFakeTimers({now: 6_000_000});
    const Channel = bus(), {ES} = fakeES();
    let n = 0;
    const failing = async () => { n += 1; return new Response(JSON.stringify({detail: 'SIMULATED busy'}), {status: 503, headers: {'content-type': 'application/json'}}); };
    const a = tab({Channel, ES, startedAt: 6_000_000, fetch: failing}), b = tab({Channel, ES, startedAt: 6_000_010, fetch: failing});
    await vi.advanceTimersByTimeAsync(JOIN_MS + BEAT_MS);
    const URL = '/mia-backend/orchestrator/api/operations/board';
    await expect(a.hub.read(URL, {maxAgeMs: 12_000})).rejects.toMatchObject({message: 'HTTP 503', detail: 'SIMULATED busy', status: 503});
    await expect(b.hub.read(URL, {maxAgeMs: 12_000})).rejects.toMatchObject({detail: 'SIMULATED busy'});
    expect(n).toBe(1, 'the follower read the leader\'s failure, not the backend');
    b.hub.dropAll(); await flush();
    await expect(b.hub.read(URL, {maxAgeMs: 12_000})).rejects.toThrow('HTTP 503');
    expect(n).toBe(2);
    a.hub.close(); b.hub.close();
  });

  it('serves the framed Desk: its reads and the relayed stream', async () => {
    vi.useFakeTimers({now: 5_000_000});
    const {ES, made} = fakeES();
    const win = {location: {origin: 'http://app.test'}, l: null, addEventListener(n, f) { if (n === 'message') this.l = f; }, removeEventListener() {}};
    const hub = createDataHub({fetch: okFetch, EventSource: ES, document: null, setTimeout, clearTimeout, setInterval, clearInterval});
    const stop = hub.serveFrames(win);
    expect(win.__MM_DATA_HUB__).toEqual({v: 1});
    const posted = [];
    const frame = {closed: false, postMessage: (m) => posted.push(m)};
    win.l({origin: 'http://app.test', source: frame, data: {mm: 'hub-read', v: 1, rid: 7, url: '/api/orchestrator/picks', maxAgeMs: 8000}});
    win.l({origin: 'http://evil.test', source: frame, data: {mm: 'hub-read', v: 1, rid: 8, url: '/api/orchestrator/picks'}});   // ignored
    await flush();
    expect(posted).toEqual([{mm: 'hub-answer', rid: 7, ok: true, data: {url: '/api/orchestrator/picks', n: 1}}]);
    made[0].open(); await flush();
    made[0].emit('decision', '{"decision_id":"D1"}');
    expect(posted.slice(1)).toEqual([{mm: 'hub-stream', open: true}, {mm: 'hub-event', type: 'decision', data: '{"decision_id":"D1"}', lastEventId: 'e-1'}]);
    stop(); hub.close();
  });

  // T-1651: the stream goes through the app's orchestrator proxy, not the framed old Desk's path (which retires with it);
  // the old code opened /api/orchestrator/events. desk-poll.js keeps that path as the old Desk's default.
  it("the leader's stream opens through the orchestrator proxy", async () => {
    vi.useFakeTimers({now: 6_000_000});
    globalThis.window = {};
    try {
      const {ES, made} = fakeES();
      const hub = createDataHub({fetch: okFetch, EventSource: ES, document: null, setTimeout, clearTimeout, setInterval, clearInterval});
      expect(made.map(es => es.url)).toEqual(['/mia-backend/orchestrator/api/orchestrator/events']);
      hub.close();
    } finally { delete globalThis.window; }
    const {ES} = fakeES();
    const old = deskPoll.createEvents({setTimeout, clearTimeout, EventSource: ES});
    old.on('change', () => {});
    expect(old.facade().url).toBe('/api/orchestrator/events');
    old.close();
  });
});
