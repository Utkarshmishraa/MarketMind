// @vitest-environment node
// T-4283 (live review 20 Nov 2026): 'Ideas on this chart' of the NIFTY Nov 25400 Call listed ideas on other contracts, each with a stop in
// index points that read like a premium. A contract chart lists only the ideas on that contract and says an index level is an index stop.
// SIMULATED ideas; fails on the old code (no ideasOnChart, a bare 'stop 25,401.90').
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {ideasOnChart} from '../lib/chart-history';
import {IdeasCard} from '../components/chart/ChartCards';

const idea = (id, tradingsymbol, extra = {}) => ({idea_id: id, kind: 'OPTION', status: 'ACTIVE', contract: {tradingsymbol, label: tradingsymbol}, ...extra});
const ITEMS = [idea('a', 'NIFTY25NOV25400CE', {underlying_invalidation: 25401.9}), idea('b', 'NIFTY25DEC25400CE'), idea('c', 'NIFTY25DEC25100PE')];

describe('T-4283 ideas on a contract chart', () => {
  it('an option chart keeps only the ideas on its own contract; an index or stock chart keeps all', () => {
    expect(ideasOnChart(ITEMS, {option: true, chartSymbol: 'NIFTY25NOV25400CE'}).map(i => i.idea_id)).toEqual(['a']);
    expect(ideasOnChart(ITEMS, {option: true, chartSymbol: 'nifty25nov25400ce'}).map(i => i.idea_id)).toEqual(['a']);
    expect(ideasOnChart(ITEMS, {option: false, chartSymbol: 'NIFTY'})).toHaveLength(3);
    expect(ideasOnChart(null, {option: true, chartSymbol: 'X'})).toEqual([]);
  });
  it('the stop of an option idea is named an index stop', () => {
    const html = renderToStaticMarkup(<IdeasCard ideas={[ITEMS[0]]} />);
    expect(html).toContain('index stop 25,401.90');
  });
});
