// T-586 (push instead of poll for the Desk): while the browser's one event stream (/api/ideas/events) is open, a read a
// change event covers (desk-poll.js CHANGE_PATHS) polls only at the safety interval (PUSH_SAFETY_MS) and its event re-reads
// it at once; when the stream drops, polling at the read's own period resumes AT ONCE. Old code: the 120 s safety timer
// already armed kept running after the drop. T-3266: the Desk is one read (GET /api/ideas/desk/view) re-read on
// desk_view_changed; a Desk tab with the stream open made 11 requests a minute (15 reads), now at most one. Real data hub (one tab), a fake EventSource and fetch, fake timers, mini DOM.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';

const calls = [];
const streams = [];
class FakeES {
  constructor(url) { this.url = url; this.readyState = 0; this.l = {}; streams.push(this); }
  addEventListener(t, fn) { (this.l[t] = this.l[t] || []).push(fn); }
  close() { this.readyState = 2; }
  open() { this.readyState = 1; this.onopen?.({}); }
  drop() { this.readyState = 2; this.onerror?.({}); }
  emit(type, data) { for (const fn of this.l[type] || []) fn({data: JSON.stringify(data), lastEventId: 'e-1'}); }
}

let createRoot, QueryClient, QueryClientProvider;
beforeAll(async () => {
  vi.useFakeTimers({toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date', 'performance'], now: Date.parse('2026-11-02T05:45:00Z')});
  const bus = new EventTarget();
  globalThis.addEventListener = bus.addEventListener.bind(bus);
  globalThis.removeEventListener = bus.removeEventListener.bind(bus);
  globalThis.dispatchEvent = bus.dispatchEvent.bind(bus);
  installMiniDom();
  const kept = new Map();
  globalThis.localStorage = {getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k)};
  globalThis.location = {search: '', pathname: '/orchestrator', origin: 'http://localhost', href: 'http://localhost/orchestrator'};
  globalThis.EventSource = FakeES;
  delete globalThis.BroadcastChannel;   // one tab: the hub leads at once and opens the stream itself
  globalThis.fetch = vi.fn(async (url) => {
    calls.push({url: String(url), at: Date.now()});
    const u = String(url);
    const body = u.includes('/desk/view') ? {view: 'desk', version: 'v1', rows: [], parts: {}, day: null} : {items: []};
    return new Response(JSON.stringify(body), {status: 200, headers: {'content-type': 'application/json'}});
  });
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({QueryClient, QueryClientProvider} = await import('@tanstack/react-query'));
});
afterAll(() => { vi.useRealTimers(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

// T-3111: a healthy stream beats every 15 s (ideas/events.py) and three missed beats close it, so the fake one beats too
const run = async (ms) => { for (let t = 0; t < ms; t += 1000) await act(async () => {
  await vi.advanceTimersByTimeAsync(1000);
  if (Date.now() % 15_000 < 1000) for (const s of streams) if (s.readyState === 1) s.emit('heartbeat', {});
}); };
const viewReads = (from, to) => calls.filter(c => c.url.includes('/api/ideas/desk/view') && c.at >= from && c.at < to).length;

describe('T-586 / T-3266 the Desk is push first', () => {
  it('with the stream open the Desk view is a 120 s safety poll; desk_view_changed re-reads it; a drop resumes 15 s', async () => {
    const {useDataHubBridge} = await import('../hooks/query-core');
    const {useDeskViewRead} = await import('../components/desk/DeskView.jsx');
    const {getDataHub} = await import('../lib/data-hub');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    function Bridge() { useDataHubBridge(client); return null; }
    function Desk() { useDeskViewRead(); return null; }
    getDataHub();
    expect(streams.length).toBe(1);
    streams[0].open();
    expect(getDataHub().streamOpen()).toBe(true);
    const root = createRoot(document.createElement('div'));
    act(() => root.render(<QueryClientProvider client={client}><Bridge /><Desk /></QueryClientProvider>));
    await run(30_000);   // the first read lands; then one minute of a healthy stream
    const t0 = Date.now();
    await run(60_000);
    const perMinute = calls.filter(c => c.at >= t0 && c.at < t0 + 60_000).length;
    console.log(`T-3266 Desk tab, stream open: ${perMinute} requests in 60 s`);
    expect(perMinute, 'a Desk tab with the stream open, per minute').toBeLessThanOrEqual(1);   // was 11 (15 Desk reads)
    // the server's desk_view_changed re-reads it at once
    const t1 = Date.now();
    streams[0].emit('change', {type: 'desk_view_changed', ids: ['desk'], seq: 1});
    await run(2_000);
    expect(viewReads(t1, Date.now()), 'desk_view_changed re-reads the view').toBe(1);
    // a change the view does not name re-reads nothing on the page (the server rebuilds the view and announces it)
    const t2 = Date.now();
    streams[0].emit('change', {type: 'monitor_changed', ids: ['live:all'], seq: 2});
    await run(2_000);
    expect(viewReads(t2, Date.now())).toBe(0);
    // the stream drops: the view is read within one 15 s period and then every 15 s
    const t3 = Date.now();
    streams[0].drop();
    expect(getDataHub().streamOpen()).toBe(false);
    await run(17_000);
    expect(viewReads(t3, Date.now()), 'read within one 15 s period of the drop').toBeGreaterThanOrEqual(1);   // old code: 0
    await run(30_000);
    expect(viewReads(t3, Date.now()), 'then every 15 s').toBeGreaterThanOrEqual(3);
    act(() => root.unmount());
    client.clear();
  });
});
