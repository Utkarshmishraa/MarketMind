// T-3661: the Option chain research subject takes an index's exchange from the one index list (lib/indices.js), so
// SENSEX / BANKEX are BSE with options on BFO; the old code sent NSE for them.
import {describe, expect, it} from 'vitest';
import {researchSymbol} from '@/components/market-insight/research-model';
import {INDEX_LIST, optionExchange} from '@/lib/indices.js';

describe('research subject exchange (T-3661)', () => {
  it('a BSE index is BSE with options on BFO, before the context list is read', () => {
    for (const symbol of ['SENSEX', 'BANKEX']) {
      const s = researchSymbol(symbol);
      expect(s.kind).toBe('index');
      expect(s.exchange).toBe('BSE');
      expect(s.optionExchange).toBe('BFO');
    }
  });

  it('a context row without an exchange still reads the one list', () => {
    const s = researchSymbol('SENSEX', [{symbol: 'SENSEX', label: 'SENSEX', exchange: null, recorded: false}]);
    expect(s.exchange).toBe('BSE');
    expect(s.optionExchange).toBe('BFO');
  });

  it('an NSE index stays NSE / NFO and a stock stays NSE with no option exchange', () => {
    expect(researchSymbol('NIFTY')).toMatchObject({exchange: 'NSE', optionExchange: 'NFO'});
    expect(researchSymbol('RELIANCE')).toMatchObject({kind: 'stock', exchange: 'NSE', optionExchange: null});
  });

  it('every listed index gets the list exchange', () => {
    for (const i of INDEX_LIST) {
      expect(researchSymbol(i.symbol)).toMatchObject({exchange: i.exchange, optionExchange: optionExchange(i)});
    }
  });
});
