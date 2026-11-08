// T-2592 (target architecture view 03): ONE /monitor read per tab and ONE alert view-model.
// Old code: a Desk tab polled /monitor twice every 15 s (the shell's rail: view=alerts; the Desk: view=desk) and a
// Dashboard tab twice (view=alerts and view=dashboard): 8 requests a minute per tab. Now the rail, the Desk and the
// Dashboard read the tab's one monitor dataset (hooks/query-core DATASETS.monitor): 4 a minute, one URL. And the rail's
// needs-you count is lib/alert-view.js, the same on a Desk tab (view=desk answer) as on any other tab (view=alerts).
// Mini DOM, fake timers and a fake fetch behind the real data hub; SIMULATED payloads only, no network.
import {afterAll, afterEach, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';

const net = vi.hoisted(() => ({hub: null, urls: []}));
vi.mock('../lib/data-hub', async (actual) => ({...(await actual()), getDataHub: () => net.hub}));

// the same build in its two views (the server keeps view=desk a superset: core/ideas/tests/test_t2592_one_monitor_view.py)
const ALERTS = [
  {event_id: 'a1', alert_key: 'a1', event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'p1',
    tradingsymbol: 'NIFTY26NOV24500PE', event_at: '2026-11-02T05:40:00Z'},
  {event_id: 'a2', alert_key: 'a2', event_type: 'TARGET_APPROACHING', tier: 'action', category: 'PERSONAL_TRADE', position_id: 'p1',
    tradingsymbol: 'NIFTY26NOV24500PE', event_at: '2026-11-02T05:41:00Z'},
];
const ACTIVE = [{position_id: 'p1', key: 'p1', tradingsymbol: 'NIFTY26NOV24500PE', underlying: 'NIFTY', ltp: 101, stop: 99, link: null}];
const ITEM = {event_id: 'q1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', symbol: 'RELIANCE', desk_action: 'TAKE',
  payload: {event_type: 'ACTIVATED', side: 'BUY', underlying: 'RELIANCE', contract: {tradingsymbol: 'RELIANCE26NOV1400CE', underlying: 'RELIANCE'}}};
const ALERTS_BODY = {mode: 'LIVE', as_of: '2026-11-02T05:42:00Z', view: 'alerts', alerts: ALERTS, alerts_derived: [], active: ACTIVE,
  queue: {items: [ITEM]}, alerts_policy: {}, alert_stats: {flood: false}, counts: {queue: 1}};
const DESK_BODY = {...ALERTS_BODY, view: 'desk', active: ACTIVE.map(r => ({...r, pnl: -12, name: 'NIFTY 24500 PE'})),
  queue: {items: [{...ITEM, title: 'RELIANCE 1400 CE', payload: {...ITEM.payload, price: 12.5, detail: {stop: 10}}}],
    blocked: [], held: [], watch: [], notices: [], hard_to_exit: []},
  counts: {queue: 1, active: 1, held: 0}, closed_today: {items: []}, alert_stats: {flood: false, current_window: 2}};

let createRoot, QueryClient, QueryClientProvider, createDataHub;
beforeAll(async () => {
  const bus = new EventTarget();
  globalThis.addEventListener = bus.addEventListener.bind(bus);
  globalThis.removeEventListener = bus.removeEventListener.bind(bus);
  globalThis.dispatchEvent = bus.dispatchEvent.bind(bus);
  installMiniDom();
  const kept = new Map();
  globalThis.localStorage = {getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)),
    removeItem: (k) => kept.delete(k)};
  globalThis.location = {search: '', pathname: '/', origin: 'http://localhost', href: 'http://localhost/'};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({QueryClient, QueryClientProvider} = await import('@tanstack/react-query'));
  ({createDataHub} = await import('../lib/data-hub'));
});
afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });
afterEach(() => { vi.useRealTimers(); net.hub?.close(); net.hub = null; net.urls = []; });

function startHub() {
  net.hub = createDataHub({id: 'tab-1', document, now: () => Date.now(), setTimeout, clearTimeout, setInterval, clearInterval,
    fetch: async (url) => {
      const u = String(url);
      if (u.includes('/monitor')) net.urls.push(u);
      const body = u.includes('/monitor') ? (u.includes('view=desk') ? DESK_BODY : ALERTS_BODY) : {};
      return new Response(JSON.stringify(body), {status: 200, headers: {'content-type': 'application/json'}});
    }});
}
const flush = () => act(async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); });

/** Mounts the shell's alert rail with one page probe for 59 s of fake time; returns the /monitor requests. */
async function minuteOf(Page) {
  vi.useFakeTimers({toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'], now: Date.parse('2026-11-02T05:45:00Z')});
  startHub();
  const {useGlobalAlerts} = await import('../components/alerts-global/useGlobalAlerts.js');
  function Rail() { useGlobalAlerts('/', false); return null; }
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  const root = createRoot(document.createElement('div'));
  act(() => root.render(<QueryClientProvider client={client}><Page /><Rail /></QueryClientProvider>));
  await flush();
  for (let s = 0; s < 59; s += 1) { await act(async () => { await vi.advanceTimersByTimeAsync(1_000); }); }
  act(() => root.unmount());
  client.clear();
  return [...net.urls];
}

describe('T-2592 one /monitor read per tab', () => {
  // T-3266: the Desk page is its own one read now; the Charts Desk list is the reader that claims the Desk view
  it('the shell plus the Charts Desk list: one request per 15 s, the Desk view only', async () => {
    const {useQuery} = await import('@tanstack/react-query');
    const {datasetQuery, useDeskView} = await import('../hooks/query-core');
    const {deskMonitorOf} = await import('../components/alerts-global/monitor-paths');
    let seen = null;
    function Desk() { useDeskView(); seen = useQuery(datasetQuery('monitor', {select: deskMonitorOf})).data ?? seen; return null; }
    const urls = await minuteOf(Desk);
    expect(urls).toHaveLength(4);                                    // old code: 8 (view=alerts and view=desk)
    expect(new Set(urls.map(u => new URL(u, 'http://x').searchParams.get('view')))).toEqual(new Set(['desk']));
    expect(seen?.view).toBe('desk');
  });

  it('the shell plus the Dashboard: one request per 15 s, the compact view only', async () => {
    const {useMonitor} = await import('../components/dashboard/useDashboard.js');
    const {deskWaiting} = await import('../components/dashboard/model.js');
    let waiting = null;
    function Dashboard() { waiting = deskWaiting(useMonitor().data) ?? waiting; return null; }
    const urls = await minuteOf(Dashboard);
    expect(urls).toHaveLength(4);                                    // old code: 8 (view=alerts and view=dashboard)
    expect(new Set(urls.map(u => new URL(u, 'http://x').searchParams.get('view')))).toEqual(new Set(['alerts']));
    expect(waiting).toMatchObject({count: 1});
  });
});

describe('T-2592 one alert view-model', () => {
  it('the rail, the header chip on the Desk and on the Dashboard show the same needs-you count from one answer', async () => {
    const {alertBox} = await import('../components/alerts-global/alert-box.js');
    const {alertsChipView} = await import('../components/alerts-global/alert-count.js');
    const {railCounts, needsYou} = await import('../lib/alert-view.js');
    const now = Date.parse('2026-11-02T05:45:00Z');
    // T-3092: the new idea has its alert row in both answers
    const idea = {event_id: 'q1', alert_key: 'k-q1', event_type: 'ACTIVATED', category: 'OPTION_IDEA', tier: 'action', idea_id: 'I', event_at: '2026-11-02T05:41:00Z', tradingsymbol: 'RELIANCE26NOV1400CE'};
    const onDesk = alertBox({monitor: {...DESK_BODY, alerts: [...ALERTS, idea]}, now}), onDashboard = alertBox({monitor: {...ALERTS_BODY, alerts: [...ALERTS, idea]}, now});
    expect(onDesk.items.map(i => i.id)).toEqual(['a1', 'k-q1']);   // the stop reached (critical) and the new idea
    expect(onDashboard.needYou).toBe(onDesk.needYou);
    expect(onDesk.critical).toBe(1);
    expect(railCounts(onDesk.items)).toEqual({needYou: onDesk.needYou, critical: onDesk.critical});
    expect(onDesk.needYou).toBe(2);
    expect(alertsChipView({open: onDesk.needYou, state: 'ok'}).text).toBe('2 need you');
    // the Desk's own lane rule is the same rule: an unacknowledged critical or action alert needs you
    expect(ALERTS.filter(a => needsYou(a, false))).toHaveLength(2);
    expect(ALERTS.filter(a => needsYou(a, a.tier === 'critical'))).toHaveLength(1);
  });

  it('new since you looked: one rule for the header chip and the Desk lanes', async () => {
    const {newSince} = await import('../lib/alert-view.js');
    const seen = Date.parse('2026-11-02T05:00:00Z');   // 10:30 IST
    expect(newSince([seen - 1, seen + 1, seen + 2, NaN], seen)).toEqual({count: 2, at: '10:30', text: '2 new since 10:30'});
    expect(newSince([seen + 1], null)).toEqual({count: 0, at: '', text: ''});
  });
});
