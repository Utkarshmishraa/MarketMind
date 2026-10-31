import {describe, expect, it} from 'vitest';
import {stockChoices} from '../components/chart/stock-search.js';
import {DATASETS, datasetUrl} from '../hooks/query-core';

describe('Charts stock search', () => {
  it('uses the existing read-only server universe read', () => {
    expect(DATASETS.tickerUniverse).toMatchObject({base: 'server', path: '/tickers/universe'});
  });
  it('T-1941: reads the server route /tickers/universe (server ticker_controller; the /api prefix 404s through /mia-backend/server)', () => {
    expect(datasetUrl('tickerUniverse')).toMatch(/\/tickers\/universe$/);
    expect(datasetUrl('tickerUniverse')).not.toContain('/api/');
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
