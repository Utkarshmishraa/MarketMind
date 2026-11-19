// The Ideas round of the 19 Nov 2026 live check (T-4171 and the rows it names), page side. Seen live, in session:
// - '▲ Buy' led a put idea (an up arrow on a bearish trade);
// - before the open, choosing 'Stocks' swapped Act now / Watch / Info for 'Set for the next open' / 'Last session' (T-4056);
// - 'Not offered · VIJAYA' and 'Stop hit · PAYTM' opened a card 'The alert' with nothing in it, beside 'What fires it: No
//   reason recorded for this idea' (T-3917).
// Fixed rows as core/ideas/desk_view.py serves them; no clock, no browser, no pixels. Each test fails on the old code.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {sideWords} from '../components/desk/case/case-model';
import {caseCards} from '../components/desk/DeskView';
import {deskSections, whyTitleOf} from '../components/desk/desk-view-model';
import {pageSections} from '../components/desk/kinds';
import KindSwitcher from '../components/desk/KindSwitcher';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();

describe('the case head says what you do, without an arrow that reads as the market', () => {
  it('names the option bought or sold; a stock keeps its arrow', () => {
    expect(sideWords('BUY', 'PE')).toBe('Buy put');   // old code: '▲ Buy'
    expect(sideWords('BUY', 'CE')).toBe('Buy call');
    expect(sideWords('SELL', 'CE')).toBe('Sell call');
    expect(sideWords('SELL', 'pe')).toBe('Sell put');
    expect(sideWords('BUY', null)).toBe('▲ Buy');
    expect(sideWords('SELL', undefined)).toBe('▼ Sell');
    expect(sideWords('', 'PE')).toBe('');
  });
});

describe('the same groups under every kind choice (T-4056)', () => {
  const row = (key, band, kind, over = {}) => ({key, band, kind: 'idea', label: key, status: 'Watch', numbers: [], idea_kind: kind, side: null, underlying: null, ...over});
  const LIVE = {rows: [row('idea:N1', 'watch', 'index_options'), row('idea:S1', 'info', 'stocks'), row('idea:O1', 'info', 'stock_options')]};
  const REVIEW = {session: '2026-11-18', rows: [row('idea:L1', 'act', 'stocks', {status: 'Alerted'})]};
  const base = deskSections(LIVE);
  const ids = pick => pageSections(base, pick, REVIEW, true).map(s => s.id);

  it('before the open a kind with nothing to watch keeps Act now, Watch and Info', () => {
    const all = ids({kind: 'all', side: 'all', under: 'all'});
    expect(all).toEqual(['act', 'watch', 'info']);
    for (const kind of ['index_options', 'stock_options', 'stocks', 'strategies']) {
      expect(ids({kind, side: 'all', under: 'all'})).toEqual(all);   // old code: 'next' / 'last' under Stocks
    }
    const stocks = pageSections(base, {kind: 'stocks', side: 'all', under: 'all'}, REVIEW, true);
    expect(stocks.map(s => s.rows.map(r => r.key))).toEqual([[], [], ['idea:S1']]);
  });

  it('with nothing at all to act on or watch, every choice shows the next open and the last session', () => {
    const quiet = deskSections({rows: [row('idea:S1', 'info', 'stocks')]});
    for (const kind of ['all', 'stocks', 'index_options']) {
      expect(pageSections(quiet, {kind, side: 'all', under: 'all'}, REVIEW, true).map(s => s.id)).toEqual(['next', 'last']);
    }
    expect(pageSections(quiet, {kind: 'stocks', side: 'all', under: 'all'}, REVIEW, true)[1].rows.map(r => r.key)).toEqual(['last:idea:L1']);
  });
});

describe('an information row never opens an empty card (T-3917, T-4171)', () => {
  const NOTICE = {key: 'alert:A1', band: 'info', group: 'alert', kind: 'alert', label: 'Not offered · VIJAYA', status: 'New', numbers: [],
    why: 'Late by 22 min. The idea had already ended (closed)',
    facts: [{name: 'What happened', value: 'Not offered'}, {name: 'On', value: 'VIJAYA'}, {name: 'Price then', value: '1,012.50'}],
    case: {why: ['Late by 22 min. The idea had already ended (closed)'], levels: [], chart: {symbol: 'VIJAYA'}},
    idea_kind: 'stocks', side: null, underlying: 'VIJAYA', underlying_kind: 'stock'};
  const PAPER = {...NOTICE, key: 'alert:S1', label: 'Stop hit · PAYTM', paper_result: true,
    why: "Paper result: the idea's own tracking, not a trade of yours. Stop hit at 1,180.40.",
    facts: [{name: 'What happened', value: 'Stop hit'}, {name: 'On', value: 'PAYTM'}, {name: 'Price then', value: '1,180.40'}, {name: 'Tracking', value: 'Paper, not your trade'}],
    case: {why: ["Paper result: the idea's own tracking, not a trade of yours. Stop hit at 1,180.40."], levels: [], chart: {symbol: 'PAYTM'}},
    chips: [{text: 'Paper', tone: 'mute'}], underlying: 'PAYTM'};
  const card = (row, id) => caseCards(row).find(c => c.id === id);

  it('its first card says what happened, on what and at what price', () => {
    const t = text(render(card(NOTICE, 'row-trade').body));
    expect(card(NOTICE, 'row-trade').title).toBe('The alert');
    expect(t).toContain('What happened Not offered');
    expect(t).toContain('Price then 1,012.50');
  });

  it('its reason is under "Why", not "What fires it: No reason recorded"', () => {
    expect(whyTitleOf(NOTICE)).toBe('Why');   // old code: 'What fires it'
    const why = card(NOTICE, 'row-why');
    expect(why.title).toBe('Why');
    expect(text(render(why.body))).toContain('Late by 22 min. The idea had already ended (closed)');
    expect(whyTitleOf({kind: 'setup'})).toBe('Why');
    expect(whyTitleOf({kind: 'level'})).toBe('What fires it');
    expect(whyTitleOf({kind: 'idea'})).toBe('Why it fired');
  });

  it('a paper result says it is paper, on the card and in its reason', () => {
    expect(text(render(card(PAPER, 'row-trade').body))).toContain('Tracking Paper, not your trade');
    expect(text(render(card(PAPER, 'row-why').body))).toContain('Paper result');
  });
});

describe('the filter row keeps its place under every kind (T-4056)', () => {
  const draw = kind => render(<KindSwitcher sections={[{id: 'watch', rows: []}]} catalogue={{}} kind={kind} onChoose={() => {}} />);
  it('is drawn under All and under a kind with no side or underlying chips, so the groups below do not move', () => {
    // old code: no desk-filter-row at all unless the kind had chips (the first group's head moved by a row per choice)
    for (const kind of ['all', 'stocks', 'strategies']) expect(draw(kind)).toContain('data-testid="desk-filter-row"');
    expect(text(draw('all'))).toContain('Choose a kind above');
  });
});
