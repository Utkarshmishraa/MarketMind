// T-2558 (owner 31 Oct): every Desk card with a read of its own says in plain words what could not be read, the time of
// the last good data and a Retry that re-runs THAT read only; never an HTTP code, exception name or JSON on the face.
// Old code: the Review sections said "Could not refresh session outcomes (HTTP 503 ...)", the notes "Your notes could
// not be read: HTTP 503", the margin rows "the margin read failed (HTTP 503 ...)" and the strike line "Option chain of
// NIFTY unavailable (HTTP 503 ...)", none with a Retry. Mini DOM, every read fails with a raw server error; no network.
import {afterAll, afterEach, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {installMiniDom} from './support/mini-dom.js';

const RAW = 'HTTP 503 TypeError {"detail": "Traceback secret"}';
const calls = vi.hoisted(() => []);

let createRoot, QueryClient, QueryClientProvider;
beforeAll(async () => {
  const bus = new EventTarget();
  globalThis.addEventListener = bus.addEventListener.bind(bus);
  globalThis.removeEventListener = bus.removeEventListener.bind(bus);
  globalThis.dispatchEvent = bus.dispatchEvent.bind(bus);
  installMiniDom();
  globalThis.location = {search: '', pathname: '/orchestrator', origin: 'http://localhost', href: 'http://localhost/orchestrator'};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.fetch = vi.fn(async (url) => { calls.push(String(url)); return new Response(JSON.stringify({detail: RAW}), {status: 503, headers: {'content-type': 'application/json'}}); });
  ({createRoot} = await import('react-dom/client'));
  ({QueryClient, QueryClientProvider} = await import('@tanstack/react-query'));
});
afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });
afterEach(() => { calls.length = 0; });

const flush = () => act(async () => { for (let i = 0; i < 20; i += 1) await new Promise(r => setTimeout(r, 0)); });
const text = n => (n.nodeType === 3 ? n.nodeValue : (n.childNodes || []).map(text).join(''));
function find(n, pred) { if (pred(n)) return n; for (const c of n.childNodes || []) { const hit = find(c, pred); if (hit) return hit; } return null; }
const props = n => n[Object.keys(n).find(k => k.startsWith('__reactProps'))];

/** Renders `el`, waits for its reads to fail, checks the plain face, presses Retry once and returns the URLs read again. */
async function failedCard(el, what, url) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  const host = document.createElement('div');
  const root = createRoot(host);
  act(() => root.render(<QueryClientProvider client={client}>{el}</QueryClientProvider>));
  await flush();
  const face = text(host);
  expect(face).toContain(`Could not read ${what}`);
  expect(face).toContain('No successful read yet.');
  expect(face).not.toMatch(/503|TypeError|Traceback|detail|\{/);
  const retry = find(host, n => n.getAttribute?.('data-control') === 'retry');
  expect(retry, 'a Retry button').toBeTruthy();
  const before = calls.filter(u => u.includes(url)).length;
  const others = calls.filter(u => !u.includes(url)).length;
  await act(async () => { props(retry).onClick(); });
  await flush();
  expect(calls.filter(u => u.includes(url)).length - before, `Retry re-reads ${url} once`).toBe(1);
  expect(calls.filter(u => !u.includes(url)).length, 'and nothing else').toBe(others);
  act(() => root.unmount());
  client.clear();
}

describe('T-2558 the shared failed-read face', () => {
  it('names what is missing, the last good data in IST and Retry; no raw reason', async () => {
    const {default: ReadError} = await import('../components/ui/ReadError');
    const {lastGoodText} = await import('../lib/read-failure.js');
    const onRetry = vi.fn();
    const el = <ReadError what="the alert history" lastGood={lastGoodText('2026-11-02T05:00:00Z')} onRetry={onRetry} />;
    const html = renderToStaticMarkup(el);
    expect(html).toContain('Could not read the alert history');
    expect(html).toContain('Last good data: 2 Nov 2026, 10:30 IST.');
    expect(html).toContain('Retry');
    expect(lastGoodText(null)).toBe('No successful read yet.');
  });
});

describe('T-2558 / T-3266 the Desk view read', () => {
  it('a failed Desk read says so in plain words with Retry, which re-reads that one read only', async () => {
    const {default: DeskView} = await import('../components/desk/DeskView');
    await failedCard(<DeskView />, 'the Desk', '/api/ideas/desk/view');
  });
});