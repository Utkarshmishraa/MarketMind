import {describe, expect, it} from 'vitest';
import {scannerDetailFacts, scannerHomeRows, scannerIndicatorRows, scannerRuleRows} from '../components/market-insight/scanner-model';

describe('T-1281 Insight scanner destination mapper', () => {
  it('keeps scanner facts and Dashboard movers in one list without filling absent fields', () => {
    const rows = scannerHomeRows({rising: [{symbol: 'INFY', ltp: 1700, change_pct: 1.2, gap_pct: 0.4, pdh: 1690, pdl: 1660, tag: 'BREAKOUT_PDH', rel_volume: 1.8}]},
      {falling: [{symbol: 'TCS', currentPrice: 3000, move: -0.8}]}, value => `${value}%`);

    expect(rows).toMatchObject([
      {source: 'Scanner', direction: 'Rising', symbol: 'INFY', ltp: 1700, change: '1.2%', gap: 0.4, pdh: 1690, pdl: 1660, tag: 'BREAKOUT_PDH', relVolume: 1.8},
      {source: 'Dashboard', direction: 'Falling', symbol: 'TCS', ltp: 3000, change: '-0.8%', gap: 'Not supplied by Dashboard quotes'},
    ]);
    expect(rows[0].key).not.toBe(rows[1].key);
  });

  it('keeps server indicator values and reports absent timeframe fields', () => {
    expect(scannerIndicatorRows({tf: {'5m': {rsi14: 61}, '15m': {rsi14: 58}}}).find(row => row.indicator === 'RSI 14'))
      .toEqual({indicator: 'RSI 14', '5m': 61, '15m': 58, '60m': 'Not reported by scanner'});
  });

  it('keeps price and CE/PE rule facts from the selected-symbol response', () => {
    const data = {price: {ltp: 1700, pdc: 1680}, rules: {ce: {state: 'OBSERVED', conditions: [{id: 'trend', ok: true, value: 1700, threshold: 1680}]}}};
    expect(scannerDetailFacts(data)).toContainEqual({label: 'PDC', value: '1680'});
    expect(scannerRuleRows(data)).toMatchObject([
      {side: 'CE', state: 'OBSERVED', conditions: 'trend: met; value 1700; threshold 1680'},
      {side: 'PE', state: 'Not reported by scanner'},
    ]);
  });
});
