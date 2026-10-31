// T-1999 / T-2477 (live 31 Oct, every page): a page's settled time (core/config/ui/perf-budget.json capture: the view's
// reads and chunks until nothing starts for settleQuietMs) ended at the shell's alert code, downloaded ~1.1 s after the
// load (load event, idle, 1 s cap), then its alerts read at 1.5 s and the acks read after that, while the page's own reads
// had finished at ~0.3 s. Now the rail starts the download when it mounts and the hook reads at its own mount, beside the
// page's first reads. Old code: nothing was imported before the load event / 1 s cap, and the first read waited 1.5 s.
// Mocked module and reads, mini DOM, no network, no timers advanced.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';

const reads = vi.hoisted(() => []);
vi.mock('../components/alerts-global/LiveAlerts.jsx', () => ({default: () => 'LIVE ALERTS'}));
vi.mock('@/hooks/query-core', async (actual) => ({...(await actual()),
  readDataset: async (name) => { reads.push(name); return {view: 'alerts', queue: {items: []}, alerts: []}; }}));
vi.mock('@/lib/get-json', () => ({getJson: async (url) => { reads.push(String(url)); return null; }}));

let createRoot;
beforeAll(async () => {
  const bus = new EventTarget();
  globalThis.addEventListener = bus.addEventListener.bind(bus);
  globalThis.removeEventListener = bus.removeEventListener.bind(bus);
  globalThis.dispatchEvent = bus.dispatchEvent.bind(bus);
  installMiniDom();
  const kept = new Map();
  globalThis.localStorage = {getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)),
    removeItem: (k) => kept.delete(k)};
  document.readyState = 'loading';   // the page has not fired its load event yet (the old code waited for it)
  globalThis.location = {search: '', pathname: '/dashboard', origin: 'http://localhost', href: 'http://localhost/dashboard'};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
});
afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

describe('T-1999 the shell alerts start with the page', () => {
  it('downloads the alert code when the rail mounts, before the load event and without a timer', async () => {
    const {default: GlobalAlerts} = await import('../components/alerts-global/GlobalAlerts.jsx');
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<GlobalAlerts pathname="/dashboard" readOnly={false} />));
    expect(host.textContent).toContain('checking');   // the frame holds the box's place first
    await tick();
    await tick();
    expect(host.textContent).toBe('LIVE ALERTS');
    act(() => root.unmount());
  });

  it("reads the alerts at the hook's mount, not 1.5 s later", async () => {
    const {useGlobalAlerts} = await import('../components/alerts-global/useGlobalAlerts.js');
    function Probe() { useGlobalAlerts('/dashboard', false); return null; }
    reads.length = 0;
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<Probe />));
    await tick();
    expect(reads).toContain('monitorAlerts');
    act(() => root.unmount());
  });
});
