import {describe, expect, it} from 'vitest';
import {stockChoices} from '../components/chart/stock-search.js';
import {DATASETS, datasetUrl} from '../hooks/query-core';
import {insightRelayPath} from '../components/market-insight/lib/relay-paths.js';

describe('Charts stock search', () => {
  it('T-3610: reads the stock list of market-data (its allow-list relay), not the retired broker ticker universe', () => {
    expect(DATASETS.stockList).toMatchObject({base: 'next', path: '/api/market-data/market/stocks'});
    expect(datasetUrl('stockList')).toBe('/api/market-data/market/stocks');
    expect(insightRelayPath(['market', 'stocks'])).toBe('/api/market/stocks');
    expect(datasetUrl('stockList')).not.toContain('tickers');
  });
  const body = {items: [
    {symbol: 'TCS', companyName: 'Tata Consultancy Services'},
    {symbol: 'INFY', companyName: 'Infosys'},
    {symbol: 'RELIANCE', companyName: 'Reliance Industries'},
    {symbol: 'NIFTY 50', companyName: 'Index'},
    {symbol: 'bad symbol', companyName: 'Ignore invalid item'},
  ]};
  it('browses a stable alphabetic list and filters by symbol or company name', () => {
    expect(stockChoices(body).map(x => x.symbol)).toEqual(['INFY', 'RELIANCE', 'TCS']);
    expect(stockChoices(body, 'tata')).toEqual([{symbol: 'TCS', companyName: 'Tata Consultancy Services'}]);
    expect(stockChoices(body, 'inf')).toEqual([{symbol: 'INFY', companyName: 'Infosys'}]);
    expect(stockChoices(body, 'missing')).toEqual([]);
  });
  it('bounds the list and treats malformed reads as empty', () => {
    expect(stockChoices({items: Array.from({length: 60}, (_, i) => ({symbol: `S${i}`}))})).toHaveLength(20);
    expect(stockChoices(null)).toEqual([]);
    expect(stockChoices({items: {symbol: 'TCS'}})).toEqual([]);
  });
});
