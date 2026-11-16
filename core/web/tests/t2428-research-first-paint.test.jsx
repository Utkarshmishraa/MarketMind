// T-2428 (kept browser spec t895: layout shift 0.31 on the first open of Market insight · NIFTY): the research details
// were drawn under the options tool's small loading line, so when the options tool's code arrived (next/dynamic, after
// mount) it pushed the details off the screen. Now the details wait until the options tool is drawn (new content below
// moves nothing), and the loading placeholder is the same page template. Also: the Holdings "kept apart" card cut its
// Trades link off with the one-line state ellipsis (kept spec t1481). Mocked reads, no browser; fails on the old code.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act, useEffect, useState} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {installMiniDom} from './support/mini-dom.js';

const gate = vi.hoisted(() => { let open; const ready = new Promise(r => { open = r; }); return {ready, open}; });
// next/dynamic: the placeholder until the test lets the chunk "arrive", then the loaded component (as in the browser)
vi.mock('next/dynamic', () => ({default: (loader, opts = {}) => function Dynamic(props) {
  const [Comp, setComp] = useState(null);
  useEffect(() => { let live = true; gate.ready.then(() => loader()).then(m => { if (live) setComp(() => m.default || m); }); return () => { live = false; }; }, []);
  return Comp ? <Comp {...props} /> : (opts.loading ? opts.loading() : null);
}}));
// T-2507 L: the options tool draws the research cards in its own grid (extraCards); this stand-in draws their bodies
vi.mock('../components/market-insight/InsightScreen', () => ({default: ({extraCards = []}) => (
  <main data-testid="market-insight-screen">options tool{extraCards.map(c => <div key={c.id}>{c.body}</div>)}</main>)}));
vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams('symbol=NIFTY')}));
vi.mock('next/link', () => ({default: ({href, children, scroll: _s, ...p}) => <a href={href} {...p}>{children}</a>}));
vi.mock('../hooks/query-core', () => ({useDataset: () => ({data: undefined, isPending: false, error: null})}));
vi.mock('../lib/shell-session', () => ({useShellSession: () => null}));
// owner 16 Nov 2026: the shared index list (config/context) is unread here: the page uses the known indices
vi.mock('../hooks/useMarketInsight', () => ({useIndexList: () => null}));
// the page template, reduced to what this test reads (its label, its cards, its children); the mini DOM has no layout
// the one drawer scope (its own test: t2428-one-idle-drawer) moves DOM nodes the mini DOM does not model
vi.mock('../components/ui/Drawer', async (original) => ({...(await original()), DrawerProvider: ({children}) => children}));
vi.mock('../components/ui/PageLayout', () => {
  const PageLayout = ({label, cards, children}) => <div className="ui-page" data-ui-page={label}>{cards ? cards.map(c => <div key={c.id}>{c.body}</div>) : children}</div>;
  return {default: PageLayout, PageLayout};
});

const {default: ResearchPage} = await import('../components/market-insight/ResearchPage.jsx');
const {holdingsViewCards} = await import('../components/portfolio/holdings-cards.jsx');

describe('T-2428 Market insight first paint: nothing on screen moves when the options tool arrives', () => {
  beforeAll(() => {
    installMiniDom();
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  });
  afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

  it('the first paint has the options placeholder on the page template and no research details under it', () => {
    const html = renderToStaticMarkup(<ResearchPage initialParams={{symbol: 'NIFTY'}} />);
    expect(html).toContain('data-testid="research-options-detail"');
    expect(html).toContain('data-ui-page="Option chain"');
    expect(html).not.toContain('data-testid="research-price"');
    expect(html).not.toContain('More about');
  });

  it('the research details are drawn with the options tool, as cards of its one grid (T-2507 L: no second grid under it)', async () => {
    const {createRoot} = await import('react-dom/client');
    const box = document.createElement('div');
    const root = createRoot(box);
    await act(async () => { root.render(<ResearchPage initialParams={{symbol: 'NIFTY'}} />); });
    expect(box.textContent).not.toContain('options tool');
    expect(box.querySelectorAll('[data-testid]').map(n => n.getAttribute('data-testid'))).not.toContain('research-ideas');
    await act(async () => { gate.open(); await gate.ready; await new Promise(r => setTimeout(r, 0)); });
    expect(box.textContent).toContain('options tool');
    expect(box.querySelectorAll('[data-testid]').map(n => n.getAttribute('data-testid'))).toContain('research-ideas');
    // the old page drew them in a second template ("More about NIFTY 50") stacked under the options grid
    expect(box.querySelectorAll('[data-ui-page]')).toHaveLength(0);
    act(() => root.unmount());
  });
});

// UI spec HO6 (16 Nov): the "kept apart" explainer is a page-help line (About this page), no card of its own
describe('T-2428 Holdings: what is kept apart is said in the page help', () => {
  it('no explainer card; the page help names Trades › Open', async () => {
    const {HOLDINGS_PAGE_HELP} = await import('../components/portfolio/holdings-cards.jsx');
    const view = {holdings: [{symbol: 'AAA'}], actNow: [], watch: [], withNews: [], concentration: {largest: null, topThreePct: null, perStock: []},
      sectorsKnown: false, sectors: [], sectorNote: '', excluded: 0};
    expect(holdingsViewCards(view, {showRupees: true, kiteAt: null}).find(c => c.id === 'apart')).toBeUndefined();
    expect(HOLDINGS_PAGE_HELP[0].help).toContain('Trades › Open');
  });
});
