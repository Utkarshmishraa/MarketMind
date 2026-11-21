// Owner 16 Nov 2026 (P1 UI sweep): Ideas showed "Index options 21" but "Buy 0 / Sell 0", because watch rows have no
// side yet (an index level watches both). The side chips of a kind say how many rows watch with no side yet; the chips
// stay. Owner 16 Nov 2026 (Ideas by kind): the chips are the kind's own (Buy calls / Buy puts / Sell options).
// Fails on the old code: no such words. Fixed SIMULATED rows.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import KindSwitcher from '../components/desk/KindSwitcher';
import {kindCatalogue, sideChips} from '../components/desk/kinds';

const watch = n => Array.from({length: n}, (_, i) => ({key: `level:${i}`, group: 'index_level', label: 'NIFTY', band: 'watch',
  status: 'Watching', idea_kind: 'index_options', side: null, underlying: 'NIFTY'}));
const sections = rows => [{id: 'watch', rows}];
const CAT = kindCatalogue({});

describe('side chips with watch rows that have no side yet', () => {
  it('counts the rows watching with no side yet', () => {
    const s = sideChips(sections(watch(21)), CAT, 'index_options');
    expect(s.waiting).toBe(21);
    expect(Object.fromEntries(s.chips.map(c => [c.id, c.n]))).toEqual({call: 0, put: 0, sell: 0});
  });

  it('counts nothing waiting when every row has a side', () => {
    const sided = [{key: 'b', idea_kind: 'index_options', side: 'call', label: 'Buy NIFTY 17 NOV 26000 CE'}];
    expect(sideChips(sections(sided), CAT, 'index_options').waiting).toBe(0);
  });

  it('draws the words; side chips with no ideas are not drawn (owner 17 Nov 2026)', () => {
    const html = render(<KindSwitcher sections={sections(watch(21))} catalogue={CAT} kind="index_options" onChoose={() => {}} />);
    expect(html).toContain('data-testid="desk-no-side"');
    expect(html).toContain('21 watching, no side yet');
    for (const side of ['call', 'put', 'sell']) expect(html).not.toContain(`data-side="${side}"`);
  });

  it('T-4265: rows in the Info band are not called watching', () => {
    const info = watch(13).map(r => ({...r, band: 'info'}));
    const html = render(<KindSwitcher sections={[{id: 'watch', rows: []}, {id: 'info', rows: info}]} catalogue={CAT} kind="index_options" onChoose={() => {}} />);
    expect(html).toContain('13 in Info, no side yet');
    expect(html).not.toContain('watching');
    const mixed = render(<KindSwitcher sections={[{id: 'watch', rows: watch(4)}, {id: 'info', rows: info}]} catalogue={CAT} kind="index_options" onChoose={() => {}} />);
    expect(mixed).toContain('4 watching, 13 in Info, no side yet');
  });
});
