// @vitest-environment node
// T-4333 (owner 21 Nov 2026: "show it on the Research page 'What works so far'"): the edge search's one summary inside the first Results card, in the
// owner's order (proven; small edge; tuned small edge that survived real prices; positive on model prices and on real prices; positive on model prices,
// gone on real prices; too few real trades to read; no edge) with exact counts, each row's conclusion in plain words and its real-price record with its
// range, then the lists of what to forward paper trade, the weakest assumptions, what the owner decides and what the collector should record. While no
// summary is stored the card says the search has not finished, never an empty list. No internal code on screen.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/research', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {worksModel, edgeModel} = await import('../components/backtesting/works-model.js');
const {worksCard} = await import('../components/backtesting/WorksCard.jsx');

const ROW = {key: 'MY_LATE_DAY_INDEX_CALLS|signal', kind: 'RULE_LINE', rank: 1, tier: 'CORRECTED', name: 'Late-day index calls', line: 'signal', rule: 'MY_LATE_DAY_INDEX_CALLS',
  universe: 'NIFTY', frame: '5-minute bars', vehicle: 'Futures round trip on cash bars (proxy)', grade: 'SMALL EDGE', trials: 1,
  development: {n: 2162, mean_net_pct: 0.176, t: 6.3, win_pct: 59.5, net_positive: true, later_window: {days: 342, mean: 0.15}},
  confirmation: {state: 'WAITING', n: 7, mean_net_pct: 0.358}, correction: {state: 'PASSES'}, risk: {state: 'TOO_FEW_TRADES'}};
const item = (key, name, conclusion, extra = {}) => ({key, name, conclusion, why: 'clustered t 6.3', real: null, ...extra});
const EDGE = {schema: 'edge_search/1', label: 'RESEARCH / PAPER / SIMULATED · NOT CERTIFIED.', as_of: '23 Nov 2026', counts: {on_the_list: 29},
  groups: [
    {code: 'PROVEN', title: 'Proven', count: 0, items: []},
    {code: 'SMALL_EDGE', title: 'Small edge', count: 1, items: [item('MY_LATE_DAY_INDEX_CALLS|signal', 'Late-day index calls', 'waiting for more results',
      {real: {priced: 4, net_per_lot: {mean: 1250, lo: -3100, hi: 5200}, readable: false}})]},
    {code: 'TUNED_SURVIVED', title: 'Tuned small edge that survived real prices', count: 0, items: []},
    {code: 'REAL_POSITIVE', title: 'Positive on model prices and on real prices (readable)', count: 0, items: []},
    {code: 'MODEL_ONLY', title: 'Positive on model prices, gone on real prices', count: 0, items: []},
    {code: 'NOT_READABLE', title: 'Positive on model prices, too few real trades to read', count: 1, items: [item('MY_STRONG_RUNNING_TREND|signal', 'Strong running trend', 'waiting for more results')]},
    {code: 'NO_EDGE', title: 'No edge found', count: 1, items: [item('INTRADAY_44EMA_PULLBACK|CE|MODELLED', '44 EMA pullback calls', 'rejected', {why: 'forward record contradicts it'})]}],
  forward: ['Late-day index calls: paper only, from Monday'], weakest: ['26 recorded sessions, one rising market'], owner_decides: ['Whether to keep the six lane scenarios on as paper only'],
  collector: ['Option open interest and volume by strike every 5 minutes'], not_done: ['The run on real recorded prices has not been done']};
const READ = {tab: 'works', parts: {works: {state: 'OK'}}, works: {state: 'OK', label: 'RESEARCH / PAPER / SIMULATED · NOT CERTIFIED.', tiers: [{code: 'CORRECTED', words: 'Passes the correction'}],
  counts: {results: 1, rules: 1, positive_in_development: 1, positive_with_t_2_or_more: 1, confirmed_positive: 0, passes_correction: 1, passes_correction_and_confirmed: 0},
  rows: [ROW], used: [], edge_search: EDGE}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();
// the face holds the plain lines; the full record (groups, edge search, lists) opens from the card's more (owner 9 Dec 2026: summary first)
const render = card => text(renderToStaticMarkup(<>{card.body}{card.full}</>));

describe('T-4333 the edge search on the What works so far card', () => {
  it('lists the groups in the owner\'s order with their exact counts', () => {
    const m = worksModel(READ);
    expect(m.edge.groups.map(g => g.code)).toEqual(['PROVEN', 'SMALL_EDGE', 'TUNED_SURVIVED', 'REAL_POSITIVE', 'MODEL_ONLY', 'NOT_READABLE', 'NO_EDGE']);
    expect(m.edge.groups.map(g => g.count)).toEqual([0, 1, 0, 0, 0, 1, 1]);
    expect(m.edge.headline).toBe('29 rules and idea types were run through the search.');
    const html = render(worksCard({data: READ}));
    expect(html).toContain('The edge search, in order');
    expect(html.indexOf('Proven')).toBeLessThan(html.indexOf('Small edge'));
    expect(html.indexOf('Small edge')).toBeLessThan(html.indexOf('No edge found'));
  });

  it('says each row\'s conclusion and its real-price record with the range, and too few to read', () => {
    const html = render(worksCard({data: READ}));
    expect(html).toContain('Late-day index calls : waiting for more results (clustered t 6.3). On real prices: 4 priced trades on recorded prices, +₹1,250 a lot after costs');
    expect(html).toContain('too few to read');
    expect(html).toContain('44 EMA pullback calls : rejected (forward record contradicts it)');
  });

  it('adds the lists the owner asked for', () => {
    const m = worksModel(READ);
    expect(m.edge.lists.map(l => l.code)).toEqual(['notdone', 'forward', 'weakest', 'owner', 'collector']);
    const html = render(worksCard({data: READ}));
    for (const w of ['Not done yet', 'The run on real recorded prices has not been done', 'To forward paper trade from Monday', 'The weakest assumptions', 'What you decide', 'What the collector should start recording',
      'Option open interest and volume by strike every 5 minutes']) expect(html).toContain(w);
  });

  it('says the search has not finished while no summary is stored, never an empty list', () => {
    const none = {...READ, works: {...READ.works, edge_search: null}};
    expect(worksModel(none).edge).toBeNull();
    expect(edgeModel({})).toBeNull();
    expect(render(worksCard({data: none}))).toContain('The edge search on recorded prices has not finished yet.');
  });

  it('shows no internal code on screen', () => {
    expect(render(worksCard({data: READ}))).not.toMatch(/\bMODEL_ONLY\b|\bNOT_READABLE\b|\bREAL_POSITIVE\b|\bTUNED_SURVIVED\b|\bSMALL_EDGE\b|\bMY_[A-Z_]+\b|edge_search/);
  });
});
