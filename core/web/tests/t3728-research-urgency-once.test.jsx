// T-3728 reopened (live 19 Nov 2026, build a85f0aa3, Option chain at 1366 px): the head of five cards ('Past ideas on NIFTY 50'
// among them) read 'WatchWatch': the card grid draws a card's urgency word from `urgency` (T-2875) and the page's own
// research cards also passed a chip of the same word. A card says its urgency once, by `urgency` alone.
// Fails on the old code: researchCards did not exist and the cards carried a chip. Mocked reads, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/dynamic', () => ({default: () => () => null}));
vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams('symbol=NIFTY')}));
vi.mock('next/link', () => ({default: ({href, children, scroll: _s, ...p}) => <a href={href} {...p}>{children}</a>}));
vi.mock('../hooks/query-core', () => ({useDataset: () => ({data: undefined, isPending: false, error: null})}));
vi.mock('../lib/shell-session', () => ({useShellSession: () => null}));
vi.mock('../hooks/useMarketInsight', () => ({useIndexList: () => null}));

const {researchCards} = await import('../components/market-insight/ResearchPage.jsx');

const SECTIONS = [
  {id: 'ideas', title: 'Past ideas on NIFTY 50', urgency: 'watch', state: 'ok', rows: [], lead: '', more: 0},
  {id: 'ask', title: 'Ask about this', urgency: 'info', state: 'slot', subject: 'NIFTY', label: 'NIFTY 50', reason: 'Ask'},
];

describe('the research cards say their urgency once', () => {
  it('carry the urgency for the grid to word and no chip of their own', () => {
    const cards = researchCards(SECTIONS);
    expect(cards.map(c => [c.id, c.urgency])).toEqual([['ideas', 'watch'], ['ask', 'info']]);
    for (const c of cards) expect(c.chip ?? null).toBeNull();   // old: a <span class="ui-chip">Watch</span> beside the grid's own word
    expect(renderToStaticMarkup(<>{cards.map(c => <div key={c.id}>{c.body}</div>)}</>)).not.toContain('data-urgency');
  });
});
