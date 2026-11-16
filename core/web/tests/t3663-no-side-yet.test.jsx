// Owner 16 Nov 2026 (P1 UI sweep): Ideas showed "Index options 21" but "Buy 0 / Sell 0", because watch rows have no
// side yet. When a side button would count 0 while the chosen instrument has rows with no side, the side row says how
// many are watching with no side yet; the buttons stay. Fails on the old code: no such words. Fixed SIMULATED body.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskScreen} from '../components/desk/DeskView';
import * as model from '../components/desk/desk-view-model';

const NOW = Date.parse('2026-11-16T11:00:00+05:30');
const watch = n => Array.from({length: n}, (_, i) => ({key: `level:${i}`, group: 'index_level', label: `NIFTY ${25000 + i * 50}`,
  band: 'watch', status: 'Watching'}));
const body = rows => ({view: 'desk', version: 'v1', rows, parts: {}, day: null, kpis: [], scanner: null});
const page = b => render(<QueryClientProvider client={new QueryClient()}><DeskScreen now={NOW} body={b} /></QueryClientProvider>);
const sections = rows => [{id: 'watch', rows}];

describe('side buttons with watch rows that have no side yet', () => {
  it('says how many are watching with no side yet when Buy or Sell counts 0', () => {
    const counts = model.segmentButtonCounts(sections(watch(21)), 'index', 'all');
    expect(counts.inst.index).toBe(21);
    expect(counts.side).toMatchObject({buy: 0, sell: 0});
    expect(model.noSideWords(counts)).toBe('21 watching, no side yet');
  });

  it('says nothing when both sides have rows or every row has a side', () => {
    const both = [...watch(3), {key: 'b', group: 'index_option', label: 'Buy NIFTY 17 NOV 26000 CE'},
      {key: 's', group: 'index_option', label: 'Sell NIFTY 17 NOV 26000 PE'}];
    expect(model.noSideWords(model.segmentButtonCounts(sections(both), 'index', 'all'))).toBeNull();
    const sided = [{key: 'b', group: 'index_option', label: 'Buy NIFTY 17 NOV 26000 CE'}];
    expect(model.noSideWords(model.segmentButtonCounts(sections(sided), 'index', 'all'))).toBeNull();
  });

  it('draws the words beside the side buttons, which stay', () => {
    const html = page(body(watch(21)));
    expect(html).toContain('data-testid="desk-no-side"');
    expect(html).toContain('21 watching, no side yet');
    expect(html).toContain('data-segment="side:buy"');
    expect(html).toContain('data-segment="side:sell"');
  });
});
