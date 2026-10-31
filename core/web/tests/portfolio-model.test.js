import {describe, expect, it} from 'vitest';
import {applyLivePrices, buildManualHolding, livePriceCounts, livePriceState, mapPortfolioReadState, mapPortfolioView, portfolioFacts} from '../components/portfolio/model.js';

const ROWS = [
  {id: 'a', instrument: 'ALPHA', qty: 2, invested: 100, curVal: 120, pnl: 20, netChg: 20, dayChg: 2},
  {id: 'b', instrument: 'BETA', qty: 1, invested: 80, curVal: 60, pnl: -20, netChg: -25, dayChg: -1},
];

describe('portfolio view mapper', () => {
  it('maps loading, error, empty, and normal endpoint states', () => {
    expect(mapPortfolioReadState({isLoading: true}).state).toBe('loading');
    expect(mapPortfolioReadState({isError: true}).state).toBe('error');
    expect(mapPortfolioReadState({data: {rows: []}}).state).toBe('empty');
    expect(mapPortfolioReadState({data: {rows: ROWS}})).toMatchObject({state: 'normal', rows: ROWS});
  });

  it('maps filtered rows and server values into the page view', () => {
    const view = mapPortfolioView({rows: ROWS, filter: 'alp', viewMode: 'all', sortBy: 'pnl', sortDir: 'desc'});
    expect(view.sorted.map((row) => row.instrument)).toEqual(['ALPHA']);
    expect(view.summary).toMatchObject({totalInvested: 180, totalCurVal: 180, totalPnl: 0, winners: 1, losers: 1});
    expect(portfolioFacts(ROWS).best.instrument).toBe('ALPHA');
  });

  it('maps empty portfolio facts without estimating values', () => {
    expect(mapPortfolioView({rows: []})).toMatchObject({sorted: [], summary: {totalInvested: 0, totalCurVal: 0}, best: null, worst: null, concentration: 0});
  });

  it('applies a server price response and builds entered rows in the mapper', () => {
    expect(applyLivePrices(ROWS, [{symbol: 'ALPHA', ltp: 70, changePercent: 3}])[0]).toMatchObject({ltp: 70, curVal: 140, pnl: 40, netChg: 40, dayChg: 3});
    expect(buildManualHolding({instrument: 'new', qty: '2', avgCost: '10', ltp: '', dayChg: '0'}, 'c')).toMatchObject({id: 'c', instrument: 'NEW', invested: 20, curVal: 20, pnl: 0});
  });

  it('maps unavailable and malformed price payloads without assuming a prices array', () => {
    expect(livePriceState({prices: {}}, false)).toBe('UNAVAILABLE');
    expect(livePriceCounts({prices: {}})).toEqual({freshCount: 0, snapshotCount: 0});
    expect(livePriceState({prices: [{ltp: 125, ohlcFresh: true}]}, false)).toBe('LIVE');
  });
});
