// T-2110 (live 28 Oct: "Stream read takes 15.4 s (budget 500 ms)", "Charts takes 60.6 s to finish, slowest read:
// Stream 15.4 s"). Root cause: lib/page-timing.js timed every /api and /mia-backend resource entry as a data read, so
// the price stream's EventSource entry (as long as the connection lasted) became a 15.4 s "read" and stretched the
// view's busy period, and a stream read with fetch stayed "in flight" for good, so the page never settled. Now the one
// stream rule (lib/stream-paths.cjs, perf-budget.json capture.streams) keeps streams out of reads and settled time and
// reports them as connection health (time to first event). Fake observer, fetch, EventSource and clock; no network.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';

const sent = vi.hoisted(() => ({events: []}));
vi.mock('../lib/telemetry', () => ({recordEvent: (event, data) => sent.events.push({event, data}), flush: () => {}}));
vi.mock('../lib/data-hub', async (importOriginal) => ({...(await importOriginal()), getDataHub: () => null}));

let clock = 0;
let observers = {};
class FakeObserver {
  constructor(fn) { this.fn = fn; }
  observe({type}) { observers[type] = this.fn; }
}
const emit = (type, entries) => observers[type]({getEntries: () => entries});

class FakeEventSource {
  static CLOSED = 2;
  constructor(url) { this.url = url; this.listeners = {}; FakeEventSource.made.push(this); }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  dispatch(type) { for (const fn of this.listeners[type] || []) fn({type}); }
}
FakeEventSource.made = [];

const never = () => new Promise(() => {});
let fetchImpl = never;

async function beacon() {
  vi.resetModules();
  return import('../lib/page-timing');
}

beforeEach(() => {
  clock = 0; observers = {}; sent.events.length = 0; FakeEventSource.made = []; fetchImpl = never;
  vi.useFakeTimers({toFake: ['setInterval', 'clearInterval', 'setTimeout', 'clearTimeout']});
  vi.stubGlobal('performance', {now: () => clock, timeOrigin: 0});
  vi.stubGlobal('PerformanceObserver', FakeObserver);
  vi.stubGlobal('document', {hidden: false, addEventListener() {}});
  vi.stubGlobal('window', {location: {origin: 'http://localhost'}, addEventListener() {},
    fetch: (...args) => fetchImpl(...args), EventSource: FakeEventSource});
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

const at = ms => { clock = ms; vi.advanceTimersByTime(250); };
const timings = () => sent.events.filter(e => e.event === 'page_timing').map(e => e.data);

describe('streams in the page timing', () => {
  it('the price stream entry is neither a read nor part of the settled time (old: a 15.4 s read, settled 15.5 s)', async () => {
    const {pageView} = await beacon();
    pageView('/chart');
    emit('resource', [
      {name: 'http://localhost/api/market-insight/market/indices', startTime: 50, duration: 150, responseEnd: 200, initiatorType: 'fetch', transferSize: 900},
      {name: 'http://localhost/mia-backend/server/zerodha/prices/stream?symbols=NSE%3ANIFTY', startTime: 100, duration: 15_400, responseEnd: 15_500, initiatorType: 'other'},
      {name: 'http://localhost/mia-backend/orchestrator/api/orchestrator/events', startTime: 120, duration: 9_000, responseEnd: 9_120, initiatorType: 'other'},
    ]);
    at(20_000);
    const [row] = timings();
    expect(row).toMatchObject({page: '/chart', settled: true, settled_ms: 200, reads_total: 1});
    expect(row.reads.map(r => r.path)).toEqual(['/api/market-insight/market/indices']);
  });

  it('an open stream never keeps a page loading and is reported as connection health (old: never settled)', async () => {
    const {pageView} = await beacon();
    pageView('/chart');
    const es = new window.EventSource('/mia-backend/server/zerodha/prices/stream?symbols=INFY');
    expect(es).toBeInstanceOf(FakeEventSource);
    expect(window.EventSource.CLOSED).toBe(2);          // callers comparing readyState keep the statics
    window.fetch('/mia-backend/orchestrator/api/orchestrator/events');   // a stream read with fetch, never answered
    clock = 300; es.dispatch('message');
    clock = 900; es.dispatch('message');                 // only the first event counts
    at(12_000);
    const [row] = timings();
    expect(row).toMatchObject({settled: true, settled_ms: 0, reads_total: 0});
    expect(row.pending).toBeUndefined();
    expect(row.streams).toEqual([
      {path: '/mia-backend/orchestrator/api/orchestrator/events', first_event_ms: null, errors: 0},
      {path: '/mia-backend/server/zerodha/prices/stream', first_event_ms: 300, errors: 0},
    ]);
  });

  it('an answer that turns out to be text/event-stream stops counting at its headers and is not timed as a read', async () => {
    const {pageView} = await beacon();
    pageView('/system');
    fetchImpl = async () => new Response('', {headers: {'content-type': 'text/event-stream; charset=utf-8'}});
    clock = 40;
    await window.fetch('/api/some/live-feed');
    emit('resource', [{name: 'http://localhost/api/some/live-feed', startTime: 40, duration: 30_000, responseEnd: 30_040, initiatorType: 'fetch'}]);
    at(12_000);
    const [row] = timings();
    expect(row).toMatchObject({settled: true, settled_ms: 0, reads_total: 0});
    expect(row.streams).toEqual([{path: '/api/some/live-feed', first_event_ms: 0, errors: 0}]);
  });

  it('a plain data read still counts: an unanswered one keeps the view loading', async () => {
    const {pageView} = await beacon();
    pageView('/dashboard');
    window.fetch('/api/market-insight/signals/atm-signals');
    at(12_000);
    expect(timings()).toEqual([]);
  });
});

describe('the one stream rule', () => {
  it('names the price stream and the decisions event stream, never the WebSocket health read', async () => {
    const {entryKind} = await beacon();
    const kind = (name, extra = {}) => entryKind({name, ...extra}, new Set(), 'http://localhost')?.kind;
    expect(kind('http://localhost/mia-backend/server/zerodha/prices/stream?symbols=A')).toBe('stream');
    expect(kind('http://localhost/mia-backend/orchestrator/api/orchestrator/events')).toBe('stream');
    expect(kind('http://localhost/api/anything', {contentType: 'text/event-stream'})).toBe('stream');
    expect(kind('http://localhost/api/shell/stream')).toBe('read');
    expect(kind('http://localhost/_next/static/chunk.js', {initiatorType: 'script'})).toBe('chunk');
  });
});
