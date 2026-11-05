// T-1928 / T-2463 / T-2470 / T-2472 / T-2477 / T-2324 (perf probe 30 Oct 20:27 - 31 Oct 03:00 IST: every page settled at
// 3.1-3.3 s against its 3 s budget, while its own reads took < 0.5 s): the slowest read of every page was the shell's
// WS line, GET /api/shell/stream, 3.0 s each time: the collector rests in the evening (T-2344) and the route waits its
// 3 s limit for the collector's /health. That line shows in one place only, the Market panel's details ("?" or Learn
// mode), yet the shell read it on every page load. Now it is read only while those details are shown.
// Mounted with React's client renderer on the mini DOM (tests/support/mini-dom.js); every read is mocked and recorded.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';

const NOW = Date.parse('2026-10-30T21:00:00+05:30');
const reads = vi.hoisted(() => []);
const board = vi.hoisted(() => ({health: {}}));   // the lean board view /api/shell/health answers
vi.mock('../lib/get-json.js', () => ({getJson: async (url) => {
  reads.push(String(url));
  if (String(url).endsWith('/api/shell/health')) return board.health;
  return String(url).endsWith('/api/shell/stream') ? {state: 'unreadable', reason: 'signal engine did not answer in 3 s'} : {};
}}));
vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}})}));
vi.mock('next/link', () => ({default: ({href, prefetch, children, ...rest}) => <a href={href} {...rest}>{children}</a>}));   // eslint-disable-line no-unused-vars

let createRoot, QueryClient, QueryClientProvider, useShellStatus, StatusChips;
beforeAll(async () => {
  vi.useFakeTimers({now: NOW, toFake: ['Date', 'setInterval', 'clearInterval', 'setTimeout', 'clearTimeout']});
  installMiniDom();
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  const store = new Map();
  globalThis.localStorage = {getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k)};
  globalThis.location = {search: '', pathname: '/dashboard', origin: 'http://localhost', href: 'http://localhost/dashboard'};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({QueryClient, QueryClientProvider} = await import('@tanstack/react-query'));
  ({useShellStatus} = await import('../lib/use-shell-status.js'));
  ({default: StatusChips} = await import('../components/shell/StatusChips.jsx'));   // owner 4 Nov 2026: the chips' details
  await import('../components/shell/MarketWhy.jsx');   // T-2524: the details' lazy code, here before the fake clock runs
});
afterAll(() => { vi.useRealTimers(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

const flush = ms => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const streamReads = () => reads.filter(u => u.endsWith('/api/shell/stream')).length;

/** The shell's status hook feeding the header's status chips, as Shell.jsx wires them (`learn` = the details are shown). */
function Strip({learn}) {
  const status = useShellStatus();
  return <StatusChips status={status} now={Date.now()} risk={null} learn={learn} />;
}

describe('T-1928: the shell reads the WS line only while the panel details show it', () => {
  it('a page load reads the strip without the WS line; showing the details reads it, and its words show the answer', async () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<QueryClientProvider client={client}><Strip learn={false} /></QueryClientProvider>));
    await flush(20_000);   // the first reads and a full poll period
    expect(reads.some(u => u.includes('/session/mode')), 'the strip reads its status').toBe(true);
    expect(streamReads()).toBe(0);   // old code: 1 on the load (and one per poll), 3 s each while the collector rests
    act(() => root.render(<QueryClientProvider client={client}><Strip learn /></QueryClientProvider>));
    await flush(10);   // T-2524: the details' lazy code mounts, then reads
    await flush(10);
    expect(streamReads()).toBe(1);
    expect(host.textContent).toContain('Kite stream unreadable: signal engine did not answer in 3 s');
    act(() => root.unmount());
    client.clear();
  });

  // T-2523: the board (the shell's own health read) says capture RESTING: the details say so at once and the stream is
  // never read, also not while the board answer is on its way (old code: a read on mount and one per poll while the
  // details show, 3 s each while the collector rests)
  it('while the board says capture RESTING the details show it at once and never read the stream', async () => {
    reads.length = 0;
    board.health = {schema: 'mm.shell_health.v1', computed_at: '2026-10-30T15:29:00Z',
      header: {data: {capture: 'RESTING', capture_reason: "the collector rests after the day's work", market_open: false}}};
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<QueryClientProvider client={client}><Strip learn /></QueryClientProvider>));
    await flush(40_000);   // the first reads and more than two stream poll periods
    expect(reads.some(u => u.endsWith('/api/shell/health')), 'the strip reads the board facts').toBe(true);
    expect(streamReads()).toBe(0);
    expect(host.textContent).toContain("Kite stream resting: the collector rests after the day's work");
    act(() => root.unmount());
    client.clear();
    board.health = {};
  });
});
