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

describe('T-2558 each Desk card with its own read', () => {
  it('Review > Today: the ideas\' outcomes of the day', async () => {
    const {PORTED} = await import('../components/desk/ReviewSections.jsx');
    await failedCard(<PORTED.today />, "the ideas' outcomes of this day", '/session-outcomes');
  });
  it('Review > Why no alert', async () => {
    const {PORTED} = await import('../components/desk/ReviewSections.jsx');
    await failedCard(<PORTED.quiet />, 'why no alert came', '/why-quiet');
  });
  it("Review > Why no alert: a viewer refused the day's story (it holds the owner's alerts) sees no failure", async () => {
    const {PORTED} = await import('../components/desk/ReviewSections.jsx');
    const failing = globalThis.fetch;
    globalThis.fetch = vi.fn(async url => (String(url).includes('/why-quiet/day')
      ? new Response(JSON.stringify({detail: 'owner only'}), {status: 403, headers: {'content-type': 'application/json'}})
      : new Response(JSON.stringify({families: []}), {status: 200, headers: {'content-type': 'application/json'}})));
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<QueryClientProvider client={client}><PORTED.quiet /></QueryClientProvider>));
    await flush();
    expect(globalThis.fetch.mock.calls.some(([u]) => String(u).includes('/why-quiet/day'))).toBe(true);
    expect(text(host)).not.toContain('Could not read');
    act(() => root.unmount());
    client.clear();
    globalThis.fetch = failing;
  });
  it('Review > Alert history', async () => {
    const {PORTED} = await import('../components/desk/ReviewSections.jsx');
    await failedCard(<PORTED.alerts />, "today's alert history", '/alerts/history');
  });
  it('the idea\'s process notes', async () => {
    const {default: ProcessNote} = await import('../components/desk/ProcessNote.jsx');
    await failedCard(<ProcessNote ideaId="I-1" readOnly save={() => {}} />, 'your notes on this idea', '/list/I-1/process');
  });
  it('the option strike context line', async () => {
    const {default: OptionWallsLine} = await import('../components/desk/OptionWallsLine.jsx');
    const row = {kind: 'watch', src: {payload: {contract: {underlying: 'NIFTY', strike: 22900, option_type: 'CE'}}}, waitFacts: {voidAt: 22880}};
    await failedCard(<OptionWallsLine row={row} now={Date.parse('2026-11-02T11:00:00+05:30')} />, 'the NIFTY option chain', '/oi/analytics/NIFTY');
  });
  it('the Size card\'s margin read', async () => {
    const {default: SizeCard} = await import('../components/desk/SizeCard.jsx');
    // a futures idea (margin, not cash): the selected idea's one margin read
    const row = {kind: 'idea', src: {event_id: 'E-1', tradingsymbol: 'NIFTY26NOVFUT', exchange: 'NFO', side: 'BUY',
      sizing: {cash_per_lot: null, unavailable: {margin: 'needs the margin'}, loss_per_lot_at_stop: 900}, payload: {side: 'BUY'}},
      idea: {side: 'BUY', lot_size: 75, entry: 24400, stop: 24300}};
    await failedCard(<SizeCard row={row} budget={null} room={null} />, "Kite's margin for this idea", '/risk-budget/size');
  });
});
