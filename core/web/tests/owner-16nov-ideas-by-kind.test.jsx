// Owner 16 Nov 2026 ("the alerts page needs a serious redesign by alert kind, so the user can comfortably choose: Index
// options (buy/sell), Stock options (buy/sell), Stocks (buy, with a tentative timeline to hold), Hedging, and every kind of
// idea this system can generate"): Ideas opens with a kind switcher (Index options · Stock options · Stocks · Strategies
// and hedges · All) with live counts, side chips and the indices or stocks covered; an empty kind or a side MarketMind does
// not produce says so in one plain line; the selected row draws as cards in the main column's grid, the kind's facts first.
// Old behaviour: instrument / side / index buttons (no Strategies kind, no hold time, no line for what is not produced) and
// the selected row as one box over the case. Fixed SIMULATED bodies, a fixed clock; behaviour only, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskCase, DeskScreen} from '../components/desk/DeskView';
import KindSwitcher from '../components/desk/KindSwitcher';
import {deskSections, screenStrings} from '../components/desk/desk-view-model';
import {KINDS, NOT_YET, emptyLine, kindCatalogue, kindCounts, kindSections} from '../components/desk/kinds';

const NOW = Date.parse('2026-11-16T10:40:00+05:30');
const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|\bindex_options\b|\bstock_options\b|\bBREAKOUT\b|\bFLASH\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const row = (key, band, group, label, status, extra = {}) => ({key, band, group, label, status, numbers: [], why: null, at: null,
  kind: 'idea', ...extra});
const HOLD = 'About 2-10 sessions (swing)';   // as the server serves it from config (pytest pins the config source)
const KINDS_SERVED = [
  {id: 'index_options', title: 'Index options', covers: ['NIFTY', 'BANKNIFTY', 'SENSEX'],
    watches: 'Watches NIFTY 50, Bank NIFTY, SENSEX: a candle close past the last session\'s high or low.',
    sides: [{id: 'call', label: 'Buy calls', produced: true}, {id: 'put', label: 'Buy puts', produced: true},
      {id: 'sell', label: 'Sell options', produced: false, line: NOT_YET}]},
  {id: 'stock_options', title: 'Stock options', covers: [], watches: 'Watches F&O stocks from the evening list.',
    sides: [{id: 'call', label: 'Buy calls', produced: true}, {id: 'put', label: 'Buy puts', produced: true},
      {id: 'sell', label: 'Sell options', produced: false, line: NOT_YET}]},
  {id: 'stocks', title: 'Stocks', covers: [], watches: 'Watches NIFTY 500 stocks for breakouts and pullbacks.',
    sides: [{id: 'buy', label: 'Buy', produced: true}]},
  {id: 'strategies', title: 'Strategies and hedges', covers: ['NIFTY'], watches: 'Multi-leg setups on NIFTY 50.',
    sides: [{id: 'debit', label: 'Debit spreads and straddles', produced: true}, {id: 'credit', label: 'Credit spreads and condors', produced: true},
      {id: 'hedge', label: 'Hedges for your holdings', produced: false, line: NOT_YET}]}];
const OPT = row('idea:O1', 'act', 'index_option', 'Buy NIFTY NOV 25300 CE (SIMULATED)', 'Ready', {idea_kind: 'index_options', side: 'call',
  underlying: 'NIFTY', underlying_kind: 'index', facts: [{name: 'Contract', value: 'NIFTY NOV 25300 CE (SIMULATED)'},
    {name: 'Entry', value: '120.50'}, {name: 'Stop', value: '101.25'}, {name: 'Targets', value: '140.00 · 160.00'},
    {name: 'Risk per lot', value: '₹1,444'}, {name: 'Cancelled if', value: 'NIFTY below 25,120.00'}],
  case: {why: ['Trigger: the 10:30 candle close of NIFTY'], levels: [{key: 't2', name: 'T2', value: '160.00'}], chart: {symbol: 'NIFTY'}}});
const PUT = row('idea:O2', 'watch', 'stock_option', 'Buy PAGEIND NOV 31000 PE (SIMULATED)', 'Watch', {idea_kind: 'stock_options', side: 'put',
  underlying: 'PAGEIND', underlying_kind: 'stock'});
const STOCK = row('idea:S1', 'watch', 'stock', 'Buy RELIANCE (SIMULATED)', 'Watch', {idea_kind: 'stocks', side: 'buy', underlying: 'RELIANCE',
  underlying_kind: 'stock', hold: HOLD, facts: [{name: 'Buy zone', value: '1,198.00 to 1,200.00'}, {name: 'Stop', value: '1,180.00'},
    {name: 'Hold', value: HOLD}, {name: 'Risk per share', value: '20.00'}]});
const LEVEL = row('level:NIFTY', 'watch', 'index_level', 'NIFTY', 'Watch', {kind: 'level', idea_kind: 'index_options', side: null,
  underlying: 'NIFTY', underlying_kind: 'index'});
const ALERT = row('alert:A1', 'info', 'alert', 'Plan exit reached · X', 'Seen', {kind: 'alert', idea_kind: null, side: null});
const BODY = {view: 'desk', version: 'v1', parts: {}, kpis: [], scanner: null, kinds: KINDS_SERVED,
  rows: [OPT, PUT, STOCK, LEVEL, ALERT]};
const CAT = kindCatalogue(BODY);
const page = body => render(<QueryClientProvider client={new QueryClient()}><DeskScreen now={NOW} body={body} /></QueryClientProvider>);

describe('the kind switcher (view model)', () => {
  it('is in the owner\'s order and counts the served rows by kind; All counts every row', () => {
    expect(KINDS.map(([, t]) => t)).toEqual(['Index options', 'Stock options', 'Stocks', 'Strategies and hedges', 'All']);
    expect(kindCounts(deskSections(BODY))).toEqual({index_options: 2, stock_options: 1, stocks: 1, strategies: 0, all: 5});
  });
  it('filters by kind, side and underlying; the act now / watch / info bands stay', () => {
    const keys = (...a) => kindSections(deskSections(BODY), ...a).map(s => [s.id, s.rows.map(r => r.key)]);
    expect(keys('index_options')).toEqual([['act', ['idea:O1']], ['watch', ['level:NIFTY']], ['info', []]]);
    expect(keys('index_options', 'call')).toEqual([['act', ['idea:O1']], ['watch', []], ['info', []]]);
    expect(keys('stock_options', 'put', 'PAGEIND')[1]).toEqual(['watch', ['idea:O2']]);
    expect(keys('all', 'call', 'NIFTY').flatMap(([, r]) => r)).toHaveLength(5);   // All filters nothing
  });
  it('an empty kind says what it watches; a side not produced says so; a kind with rows says nothing', () => {
    expect(emptyLine(CAT, 'strategies', 'all', 0)).toBe('Nothing in Strategies and hedges right now. Multi-leg setups on NIFTY 50.');
    expect(emptyLine(CAT, 'index_options', 'sell', 0)).toBe(NOT_YET);
    expect(emptyLine(CAT, 'strategies', 'hedge', 0)).toBe(NOT_YET);
    expect(emptyLine(CAT, 'index_options', 'all', 2)).toBeNull();
  });
});

describe('the kind switcher (drawn)', () => {
  it('draws every kind with its count, wrapping, and the page starts on All', () => {
    const html = page(BODY);
    expect(html).toContain('data-testid="desk-kind-switcher"');
    for (const [id] of KINDS) expect(html).toContain(`data-kind="${id}"`);
    expect(text(html)).toMatch(/Index options 2 Stock options 1 Stocks 1 Strategies and hedges 0 All 5/);
  });
  it('an empty kind is shown with its plain line and its not-produced sides, never hidden', () => {
    const html = render(<KindSwitcher sections={deskSections(BODY)} catalogue={CAT} kind="strategies" onChoose={() => {}} />);
    const t = text(html);
    expect(t).toContain('Nothing in Strategies and hedges right now.');
    expect(t).toContain('Hedges for your holdings: MarketMind does not produce these yet.');
    // owner 17 Nov 2026: no side has ideas, so no side row (the not-produced line above says it in place)
    expect(html).not.toContain('data-side="hedge"');
  });
  it('inside Index options: every index it covers with counts; one side with ideas draws no side row (owner 17 Nov)', () => {
    const t = text(render(<KindSwitcher sections={deskSections(BODY)} catalogue={CAT} kind="index_options" onChoose={() => {}} />));
    expect(t).not.toContain('Buy calls 1');
    expect(t).not.toContain('Buy puts 0');
    expect(t).not.toContain('Sell options not yet');
    expect(t).toMatch(/NIFTY 50 2 Bank NIFTY 0 SENSEX 0/);
  });
});

describe('the selected idea as cards in the main column', () => {
  it('an option idea: its trade facts card first, then why it fired and the levels, open by default', () => {
    const html = render(<DeskCase row={OPT} now={NOW} />);
    expect([...html.matchAll(/data-card="([a-z-]+)"/g)].map(m => m[1])).toEqual(['row-trade', 'row-why', 'row-levels', 'row-news', 'row-mood']);   // T-4056: every idea's case cards
    expect(html).not.toContain('data-folded');
    const t = text(html);
    for (const s of ['The option trade', 'Contract', 'Targets 140.00 · 160.00', 'Risk per lot ₹1,444', 'Cancelled if NIFTY below 25,120.00',
      'Why it fired', 'Levels to watch']) expect(t).toContain(s);
  });
  it('a stock idea shows its hold-time words as served', () => {
    const t = text(render(<DeskCase row={STOCK} now={NOW} />));
    expect(t).toContain('The stock trade');
    expect(t).toContain(`Hold ${HOLD}`);
    expect(t).toContain('Risk per share 20.00');
  });
  it('a Strategy idea shows its legs and what it hedges', () => {
    const strat = row('alert:SA1', 'watch', 'strategy', 'Strategy idea · NIFTY iron condor', 'Not certified', {kind: 'strategy',
      idea_kind: 'strategies', side: 'credit', facts: [{name: 'Max loss', value: '₹10,500'},
        {name: 'Hedge', value: 'The bought calls and puts cap the loss of the sold calls and puts.'}],
      legs: ['Sell 1 lot 23,500 PE at ₹60.50 (lot 75)', 'Buy 1 lot 23,300 PE at ₹30.50 (lot 75)']});
    const html = render(<DeskCase row={strat} now={NOW} />), t = text(html);
    expect(html).toContain('data-testid="desk-decision"');   // owner 16 Nov 2026: the legs lead the card
    expect(t).toContain('The setup');
    expect(t).toContain('Sell 1 lot 23,500 PE');
    expect(t).toContain('cap the loss of the sold calls and puts');
  });
});

describe('plain words', () => {
  it('no internal code in anything the page draws', () => {
    expect(screenStrings({...BODY, rows: [...BODY.rows]}, NOW).filter(s => CODE.test(s))).toEqual([]);
    for (const kind of ['index_options', 'stock_options', 'stocks', 'strategies']) {
      const t = text(render(<KindSwitcher sections={deskSections(BODY)} catalogue={CAT} kind={kind} onChoose={() => {}} />));
      expect(t).not.toMatch(CODE);
    }
    expect(text(page(BODY))).not.toMatch(CODE);
  });
});
