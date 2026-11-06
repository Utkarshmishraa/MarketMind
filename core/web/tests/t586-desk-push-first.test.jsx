// T-586 (push instead of poll for the Desk): while the browser's one event stream (/api/ideas/events) is open, every
// read a change event covers (desk-poll.js CHANGE_PATHS: /monitor, ideas, inbox, alert history and acks, positions,
// the NIFTY card) polls only at the safety interval (PUSH_SAFETY_MS) and its event re-reads it at once; when the
// stream drops, polling at the read's own period resumes AT ONCE. Old code: the 120 s safety timer already armed kept
// running after the drop, so the Desk's list was not read for up to two minutes without push. Also measures a Desk tab's
// requests per minute with the stream open. Real data hub (one tab), a fake EventSource and fetch, fake timers, mini DOM.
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
    // the picks board states its own evaluation period (picks.yaml board.evaluate_seconds, served as rules.evaluate_seconds)
    const body = u.includes('/monitor') ? {view: 'desk', as_of: new Date().toISOString(), queue: {items: []}, active: [], alerts: []}
      : u.includes('/picks') ? {rules: {evaluate_seconds: 15}, picks: [], more: [], events: []} : {items: []};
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
const monitorReads = (from, to) => calls.filter(c => c.url.includes('/api/ideas/monitor') && c.at >= from && c.at < to).length;

describe('T-586 the Desk is push first', () => {
  it('with the stream open the Desk list is a 120 s safety poll; when the stream drops, its 15 s poll resumes at once', async () => {
    const {useDataHubBridge} = await import('../hooks/query-core');
    const {useDeskReads} = await import('../components/desk/useDeskReads.js');
    const {getDataHub} = await import('../lib/data-hub');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    function Bridge() { useDataHubBridge(client); return null; }
    function Desk() { useDeskReads(); return null; }
    getDataHub();
    expect(streams.length).toBe(1);
    streams[0].open();
    expect(getDataHub().streamOpen()).toBe(true);
    const root = createRoot(document.createElement('div'));
    act(() => root.render(<QueryClientProvider client={client}><Bridge /><Desk /></QueryClientProvider>));
    await run(30_000);   // first reads land; then one minute of a healthy stream
    const t0 = Date.now();
    await run(60_000);
    const perMinute = calls.filter(c => c.at >= t0 && c.at < t0 + 60_000).length;
    const byPath = {};
    for (const c of calls.filter(c => c.at >= t0 && c.at < t0 + 60_000)) { const p = new URL(c.url, 'http://x').pathname.replace(/^.*\/api\/ideas/, ''); byPath[p] = (byPath[p] || 0) + 1; }
    console.log(`T-586 Desk tab, stream open: ${perMinute} requests in 60 s ${JSON.stringify(byPath)}`);
    expect(monitorReads(t0, Date.now()), 'the Desk list with push').toBeLessThanOrEqual(1);
    // every event-covered Desk read waits for its event; what still polls is what no change event covers (measured 1 Nov,
    // one-minute window: picks 4 (T-2615), the NIFTY side 4, plan, budget and risk-day 1 each; T-2616: observed signals
    // are sampled by the server, which announces observed_changed, so they wait for the event (was 6 a minute)
    expect(Object.keys(byPath).filter(p => /^\/(monitor|ideas|inbox|alerts\/history|alerts\/acks|nifty-context|observed-signals)$/.test(p)), 'covered reads polled').toEqual([]);
    // T-2615 step 1: picks at the board's own evaluation period (15 s, from its answer), was every 10 s (6 a minute)
    expect(byPath['/picks'], 'picks per minute').toBeLessThanOrEqual(4);
    expect(perMinute, 'a Desk tab with the stream open, per minute').toBeLessThanOrEqual(11);   // was 19, then 17 (T-2615)
    // T-2616: observed_changed re-reads the observed board at once
    const tObs = Date.now();
    streams[0].emit('change', {type: 'observed_changed', ids: ['s1'], seq: 0});
    await run(2_000);
    expect(calls.filter(c => c.url.includes('/observed-signals') && c.at >= tObs).length, 'observed_changed re-reads the board').toBe(1);
    // a change event re-reads it at once
    const t1 = Date.now();
    streams[0].emit('change', {type: 'monitor_changed', ids: ['live:all'], seq: 1});
    await run(2_000);
    expect(monitorReads(t1, Date.now()), 'monitor_changed re-reads the list').toBe(1);
    // the stream drops: the list is read at once and then every 15 s
    const t2 = Date.now();
    streams[0].drop();
    expect(getDataHub().streamOpen()).toBe(false);
    // (the answer the event read 2 s ago is still fresh, so the drop re-arms the poll at 15 s instead of reading again)
    await run(17_000);
    expect(monitorReads(t2, Date.now()), 'read within one 15 s period of the drop').toBeGreaterThanOrEqual(1);   // old code: 0 (the 120 s timer)
    await run(30_000);
    expect(monitorReads(t2, Date.now()), 'then every 15 s').toBeGreaterThanOrEqual(3);
    act(() => root.unmount());
    client.clear();
  });
});
