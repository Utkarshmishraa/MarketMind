// @vitest-environment node
// T-4284 (live review 20 Nov 2026): switching the range on Charts showed a red 'Last — · Unavailable' pill and swapped the first tile row
// for other tiles for about 2 s. While the candles load the pill reads 'loading' (never red) and the tiles are the loaded chart's own
// five, greyed. SIMULATED state, no fetch; fails on the old code.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {chartKpis} from '../components/chart/chart-kpis';
import {Toolbar} from '../components/chart/ChartToolbar';

const none = {closed: [], lastPrice: null, age: {tone: 'UNAVAILABLE', text: 'Last price is not available'}};
const labels = (view, d = none) => chartKpis({d, view, staleSeconds: 60, loading: true}).map((k) => k.label);

describe('T-4284 a range that is loading keeps the chart\'s tiles', () => {
  it('without a trade: price, level above, level below, high-low, volume (an index: its change from the open)', () => {
    expect(labels({trade: null})).toEqual(['Price now', 'Level above', 'Level below', 'Chart high-low', 'Volume today']);
    expect(labels({trade: null}, {...none, indexSeries: true})).toEqual(['Price now', 'Level above', 'Level below', 'Chart high-low', 'From the open']);
  });
  it('with an open trade: the stop and Target 1 tiles', () => {
    expect(labels({trade: {status: 'OPEN', side: 'BUY', quantity: 65}})).toEqual(['Price now', 'To your stop', 'To Target 1', 'Chart high-low', 'Volume today']);
    expect(chartKpis({d: none, view: {trade: null}, loading: true}).every((k) => k.loading === true)).toBe(true);
  });
  it('the price pill is not red while the first candles load', () => {
    const props = {d: none, range: '5D', onRange: () => {}, timeframe: '15minute', onTimeframe: () => {}, onRefresh: () => {}, buttons: [], onToggle: () => {}};
    const loading = renderToStaticMarkup(<Toolbar {...props} loading />);
    expect(loading).toContain('data-age="loading"');
    expect(loading).not.toContain('Unavailable');
    const idle = renderToStaticMarkup(<Toolbar {...props} loading={false} />);
    expect(idle).toContain('data-age="UNAVAILABLE"');   // a real failure after the load stays red
  });
});
