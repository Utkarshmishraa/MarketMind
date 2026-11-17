// T-3812 (owner 17 Nov 2026, live at 10:36, phone width: "why so many buttons now here"): the Ideas filters above the
// list. Fails on the old code: Stock options drew one chip per underlying (~50, most "1"), every side chip with a count
// of 0 ("Buy puts 0", "Sell options 0"), the kind's sentence and My strategy only / Keys and tour on rows of their own.
// Fixed rows, no clock, no browser, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import KindSwitcher from '../components/desk/KindSwitcher.jsx';
import {findWords, kindCatalogue, kindHelp, underControl, visibleSides} from '../components/desk/kinds.js';

const CAT = kindCatalogue({kinds: [{id: 'stock_options', title: 'Stock options', covers: [],
  watches: "Watches F&O stocks from the evening list, today's watch list and the breakout and breakdown scan (experimental).",
  sides: [{id: 'call', label: 'Buy calls', produced: true}, {id: 'put', label: 'Buy puts', produced: true},
    {id: 'sell', label: 'Sell options', produced: true}]}]});
const row = (sym, i, side = 'call') => ({key: `idea:${sym}:${i}`, band: 'watch', label: `Buy ${sym} CE`, idea_kind: 'stock_options',
  side, underlying: sym});
// 50 underlyings: BSE 4 ideas, CDSL 4, HDFC 3, ITC 2, PNB 2, then 45 names with 1
const MANY = [['BSE', 4], ['CDSL', 4], ['HDFC', 3], ['ITC', 2], ['PNB', 2],
  ...Array.from({length: 45}, (_, i) => [`S${String(i).padStart(2, '0')}`, 1])].flatMap(([s, n]) => Array.from({length: n}, (_, i) => row(s, i)));
const sections = rows => [{id: 'watch', rows}];
const draw = props => renderToStaticMarkup(<KindSwitcher sections={sections(MANY)} catalogue={CAT} kind="stock_options" onChoose={() => {}} {...props} />);
const unders = html => [...html.matchAll(/data-under="([^"]+)"/g)].map(m => m[1]);

describe('many underlyings: the top five as chips and a find box', () => {
  it('draws All, the five with the most ideas and one find box listing every name with its count', () => {
    const html = draw({});
    expect(unders(html)).toEqual(['all', 'BSE', 'CDSL', 'HDFC', 'ITC', 'PNB']);
    expect(html).toContain('placeholder="Find a stock: 50 with ideas"');
    expect(html.match(/<option /g)).toHaveLength(50);
    expect(html).toContain('label="S07 · 1"');
  });
  it('a chosen underlying outside the top five is one removable chip; inside the top five it is the pressed chip', () => {
    const html = draw({under: 'S07'});
    expect(html).toMatch(/data-testid="desk-under-picked"[^>]*>S07 <span class="num">1<\/span> ×/);
    expect(unders(html).filter(u => u === 'S07')).toHaveLength(1);
    const top = draw({under: 'CDSL'});
    expect(top).not.toContain('desk-under-picked');
    expect(top).toMatch(/aria-pressed="true"[^>]*data-under="CDSL"/);
    expect(underControl([{id: 'X', label: 'X', n: 1}], 'GONE')).toEqual({chips: [{id: 'X', label: 'X', n: 1}], find: null, picked: null});
  });
});

describe('few underlyings stay chips', () => {
  it('four underlyings draw four chips and no find box', () => {
    const html = renderToStaticMarkup(<KindSwitcher sections={sections(['A', 'B', 'C', 'D'].map((s, i) => row(s, i)))} catalogue={CAT}
      kind="stock_options" onChoose={() => {}} />);
    expect(unders(html)).toEqual(['all', 'A', 'B', 'C', 'D']);
    expect(html).not.toContain('desk-under-find');
  });
});

describe('sides: only those with ideas', () => {
  it('one side with ideas draws no side row; two draw only those two; a chosen empty side stays reachable', () => {
    expect(draw({})).not.toContain('data-testid="desk-side-chips"');
    const both = renderToStaticMarkup(<KindSwitcher sections={sections([...MANY, row('BSE', 9, 'put')])} catalogue={CAT}
      kind="stock_options" onChoose={() => {}} />);
    expect([...both.matchAll(/data-side="([a-z]+)"/g)].map(m => m[1])).toEqual(['all', 'call', 'put']);
    expect(both).not.toContain('data-side="sell"');
    const chips = [{id: 'call', n: 88}, {id: 'put', n: 0}, {id: 'sell', n: 0}];
    expect(visibleSides(chips, 'all')).toEqual([]);
    expect(visibleSides(chips, 'put').map(c => c.id)).toEqual(['call', 'put']);
  });
});

describe('the sentences move to the kind chip and the tools end the kind row', () => {
  it('the kind chip carries what it watches; nothing above the list repeats it; the tail is inside the kind row', () => {
    const html = draw({tail: <button type="button" data-testid="desk-help-open">Keys and tour</button>});
    expect(html).not.toContain('data-testid="desk-kind-watches"');
    expect(html).toMatch(/title="Watches F&amp;O stocks[^"]*"[^>]*data-kind="stock_options"/);
    expect(html).toMatch(/data-testid="desk-kind-switcher">.*data-testid="desk-help-open".*<\/div>.*data-testid="desk-filter-row"/s);
    expect(kindHelp(CAT, 'stock_options')).toContain('breakout and breakdown scan');
    expect(findWords('index_options', 3)).toBe('Find an index: 3 with ideas');
  });
});
