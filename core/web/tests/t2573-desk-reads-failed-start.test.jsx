// T-2573 (e2e t1481 T-1727 at 390 px, 31 Oct): the Desk's KPI strip never became ready. The Desk page starts the Desk's
// reads before its code (T-2524 startDeskReads); a read that failed there failed again when the Desk's hook mounted,
// within the same clock tick, so its errorUpdatedAt did not move and the hook's memo (keyed on time stamps only) kept
// the result without the failure: the Favoured side KPI said "Loading" forever. Fixed clock, mocked reads (every read
// fails), mini DOM, no network. Old code: err.watch stays undefined.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';

vi.mock('../lib/get-json.js', () => ({getJson: async () => { throw new Error('HTTP 503'); }}));

let createRoot, QueryClient, QueryClientProvider;
beforeAll(async () => {
  const bus = new EventTarget();
  globalThis.addEventListener = bus.addEventListener.bind(bus);
  globalThis.removeEventListener = bus.removeEventListener.bind(bus);
  globalThis.dispatchEvent = bus.dispatchEvent.bind(bus);
  installMiniDom();
  globalThis.location = {search: '', pathname: '/orchestrator', origin: 'http://localhost', href: 'http://localhost/orchestrator'};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({QueryClient, QueryClientProvider} = await import('@tanstack/react-query'));
});
afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; vi.restoreAllMocks(); });

const flush = () => act(async () => { for (let i = 0; i < 5; i += 1) await new Promise((r) => setTimeout(r, 0)); });

describe('T-2573 a read the Desk page started and that failed reaches the Desk', () => {
  it('under one fixed clock, the hook reports every failed read and the KPI strip is ready', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-10-23T06:33:00Z'));
    const {startDeskReads} = await import('../components/desk/desk-reads.js');
    const {useDeskReads} = await import('../components/desk/useDeskReads.js');
    const {deskKpis} = await import('../components/desk/desk-kpis.js');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    startDeskReads(client);
    await flush();   // the page's reads have failed before the Desk's code is there
    let reads = null;
    function Probe() { reads = useDeskReads(); return null; }
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<QueryClientProvider client={client}><Probe /></QueryClientProvider>));
    await flush();
    expect(reads.err.watch).toBe('HTTP 503');
    expect(reads.err.monitor).toBe('HTTP 503');
    expect(reads.err.riskDay).toBe('HTTP 503');
    const kpis = deskKpis({lanes: [], phase: null}, reads, Date.now());
    expect(kpis.filter((k) => k.loading).map((k) => k.id)).toEqual([]);
    act(() => root.unmount());
    client.clear();
  });
});
