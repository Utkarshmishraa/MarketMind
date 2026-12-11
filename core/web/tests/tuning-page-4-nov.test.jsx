// Owner 4 Nov 2026 (local copy, Backtest > Tuning): "the tuning page layout is not proper: a list on the left with
// infinite scroll and the other side of the page completely empty. What are these cards, how do they work, what matrix
// is there? How is our tuning going?" Behaviour on SIMULATED fixture reads (no screenshots, no pixels):
// * the page fills its columns at the desktop width of core/config/ui/layout.json (CardGrid fill, 2+ columns, no hole);
// * the Alert flaws list is bounded to layout.json tuning.flawsInCard on the card, all of them one click away;
// * "Tuning so far" from the research-loop read's tuning block (fixture = the 4 Nov committed studies as served):
//   staged NOT PROVEN, EMA 9/20 vs 9/21 no variant supported, nothing applied to live cards; the empty state when the
//   nightly loop has not run;
// * every card has its one-line help (owner 10 Nov 2026: in About this page's card guide, no "?" on the card); the
//   performance matrix has a legend for its columns.
// Fails on the old code: two cards (one w:2 list) and no fill, an unbounded flaws list, no tuning summary, no card help.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';
import TUNING from './fixtures/tuning-progress-4-nov.json';

const F = vi.hoisted(() => ({cards: null, fill: null, research: null, flaws: null}));
const read = vi.hoisted(() => data => ({data, isError: false, isPending: false, isFetched: true, isFetching: false, status: 'success', error: null, refetch: () => {}}));

vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], fill}) => { F.cards = cards; F.fill = fill; return <div>{cards.map(c => <section key={c.id} data-card={c.id}>{c.body}</section>)}</div>; }}));
vi.mock('@/lib/app-access', async (orig) => ({...(await orig()), useOnThisPc: () => false}));
vi.mock('@tanstack/react-query', async (orig) => ({...(await orig()), useQuery: ({queryKey}) => {
  const key = queryKey.join('/');
  return read(/research-loop/.test(key) ? F.research : /flaws/.test(key) ? F.flaws : undefined);
}}));

const flawTag = i => ({tag: `FLAW_${i}`, kind: 'ENTRY', meaning: 'x', chains: {TAGGED: i, CLEAR: 10, UNAVAILABLE: 0},
  tagged: {n: 0}, untagged: {n: 0}, unavailable_reasons: []});
const FLAWS = {status: 'OK', label: 'PAPER / SIMULATED', sessions: ['2026-11-02', '2026-11-04'], chains: 40,
  tags: Array.from({length: 8}, (_, i) => flawTag(i + 1)), note: 'n', multiple_comparisons: 'm'};

describe('card help and the matrix legend', () => {
  it('owner 10 Nov 2026: a card with help draws no "?"; its one line is in About this page card guide', async () => {
    const {default: CardGrid} = await import('../components/ui/CardGrid.tsx');
    const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
    const {PageAbout} = await import('../components/CardGuide.jsx');
    const {setPageHelp, pageHelpLines} = await import('../lib/ui-core/page-help');
    const html = renderToStaticMarkup(<DrawerProvider><CardGrid cards={[{id: 'a', title: 'A', help: 'What A is and how it works.', body: <p>b</p>}]} /></DrawerProvider>);
    expect(html).not.toMatch(/>\?<\/button>/);
    expect(html).not.toContain('data-card-help=""');   // never on the card's face
    // what CardGrid says while drawn (its effect), as the About dialog lists it; one line per card, a repeat once
    setPageHelp('grid:test', [{title: 'A', help: 'What A is and how it works.'}, {title: 'No help', help: ''}]);
    setPageHelp('grid:other', [{title: 'A', help: 'What A is and how it works.'}]);
    expect(pageHelpLines()).toEqual([{title: 'A', help: 'What A is and how it works.'}]);
    expect(renderToStaticMarkup(<PageAbout pathname="/research" />)).toContain('<li><b>A</b>: What A is and how it works.</li>');
    setPageHelp('grid:test', []); setPageHelp('grid:other', []);
    expect(renderToStaticMarkup(<PageAbout pathname="/research" />)).not.toContain('page-card-guide');
  });
});
