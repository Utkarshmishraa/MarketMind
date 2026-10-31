// T-2524 (next build 31 Oct: the shell every page downloads first was 186.5 KB gzip, the Desk's code one ~216 KB chunk):
// what the trimmed shell and the Desk page still DO. The import-graph checks are in t1697-shell-weight.test.js.
//  - the shell's Ask launcher draws the same button as the panel and loads the panel on the first page "Ask about this"
//    (mm:ask), which then opens with that page's symbol: nothing asked is lost;
//  - the Desk page starts the Desk's reads before the Desk's code is there (startDeskReads), and the Desk's own read
//    options are the same queries (same keys), so each read is asked once.
// Mocked reads (getJson), mini DOM, no network. Old code: lib/ask-open.js, AskLauncher and desk-reads.js did not exist.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {installMiniDom} from './support/mini-dom.js';

const reads = vi.hoisted(() => []);
vi.mock('../lib/get-json.js', () => ({getJson: async (url) => { reads.push(String(url)); return {items: []}; }}));

let createRoot, QueryClient;
beforeAll(async () => {
  const bus = new EventTarget();   // the window's own events (the mini DOM's are inert)
  globalThis.addEventListener = bus.addEventListener.bind(bus);
  globalThis.removeEventListener = bus.removeEventListener.bind(bus);
  globalThis.dispatchEvent = bus.dispatchEvent.bind(bus);
  installMiniDom();
  globalThis.requestAnimationFrame = (f) => setTimeout(f, 0);
  globalThis.location = {search: '', pathname: '/orchestrator', origin: 'http://localhost', href: 'http://localhost/orchestrator'};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({QueryClient} = await import('@tanstack/react-query'));
  await import('../components/ask/AskMarketMind.jsx');   // the lazy panel's code, here before the test asks for it
});
afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

describe('T-2524 the Ask launcher', () => {
  it('draws the same floating button as the panel, without the panel', async () => {
    const {default: AskLauncher} = await import('../components/ask/AskLauncher.jsx');
    const {default: AskMarketMind} = await import('../components/ask/AskMarketMind.jsx');
    const launcher = renderToStaticMarkup(<AskLauncher search="?symbol=SIMSTOCK" />);
    expect(launcher).toBe(renderToStaticMarkup(<AskMarketMind search="?symbol=SIMSTOCK" />));
    expect(launcher).toContain('Ask MarketMind about SIMSTOCK');
    expect(launcher).not.toContain('id="ask-panel"');
  });

  it("a page's Ask about this before the panel is loaded opens it with that symbol", async () => {
    const {default: AskLauncher} = await import('../components/ask/AskLauncher.jsx');
    const {openAsk} = await import('../lib/ask-open.js');
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<AskLauncher search="" />));
    expect(host.textContent).not.toContain('Ask about a share');
    await act(async () => { openAsk('simstock'); await new Promise((r) => setTimeout(r, 0)); });
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    expect(host.textContent).toContain('How is SIMSTOCK doing today');   // the open panel, about the page's symbol
    act(() => root.unmount());
  });
});

describe('T-2524 the Desk page starts the Desk reads', () => {
  it("starts every first-render read once, and the Desk's own queries find them", async () => {
    const {DESK_READ_NAMES, deskReadQuery, deskSource, startDeskReads} = await import('../components/desk/desk-reads.js');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    reads.length = 0;
    startDeskReads(client);
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    const first = DESK_READ_NAMES.filter((n) => n !== 'outcomes');   // the session outcomes are read only when asked
    expect(reads.length).toBe(first.length + 1);   // + the day's risk (a shared dataset the Desk reads)
    for (const n of first) expect(reads.some((u) => u.startsWith(deskSource(n))), n).toBe(true);
    expect(reads.some((u) => u.includes(deskSource('outcomes')))).toBe(false);
    // the Desk's hook asks with the same options: answered from what the page started, no second request
    for (const n of first) await client.fetchQuery(deskReadQuery(n));
    expect(reads.length).toBe(first.length + 1);
    client.clear();
  });
});
