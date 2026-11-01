// @vitest-environment node
// T-2557 (owner 31 Oct): while the Desk's first monitor read is pending the case area shows the case's cards, each with
// its title and the shared loading skeleton, never a blank box. The Desk passed cards only once a row and its ticket
// existed, so the first paint had no card (only "Loading desk…"). Fails on the old code: no card is drawn. Pending query
// fixture (every read waits), fixed clock, the first render (server render). Behaviour only, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToString} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {expectPendingCards} from './support/card-skeleton.js';
import {installMiniDom} from './support/mini-dom.js';

vi.mock('../lib/get-json.js', () => ({getJson: () => new Promise(() => {})}));

describe('T-2557 Desk cards while the monitor read is pending', () => {
  it('the case shows Decision, Size, Trade levels, Against the plan, Past results, alerts and AI note, each loading', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-10-23T06:33:00Z'));
    // the Desk is a browser-only page (dynamic, ssr: false): its first render reads the window; a 1366 x 768 laptop
    installMiniDom();
    vi.spyOn(console, 'error').mockImplementation(() => {});   // React's server-render layout-effect notes (a window exists here)
    Object.assign(globalThis, {innerWidth: 1366, innerHeight: 768,
      location: {search: '', pathname: '/orchestrator', hostname: '127.0.0.1', origin: 'http://127.0.0.1:4000', href: 'http://127.0.0.1:4000/orchestrator'}});
    const {default: DeskApp} = await import('../components/desk/DeskApp.jsx');
    const {PENDING_CASE_CARDS} = await import('../components/desk/deskCards.jsx');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToString(<QueryClientProvider client={client}><DeskApp /></QueryClientProvider>);
    const cards = expectPendingCards(html, [...PENDING_CASE_CARDS]);
    expect(cards.map(c => c.title)).toEqual(['Decision', 'Money needed per lot', 'Trade levels', 'Against the plan', 'Past results', "This idea's alerts", 'AI note']);
    expect(html).toContain('data-testid="desk-case-empty"');   // the case line still says the Desk is loading
    client.clear();
  });
});
