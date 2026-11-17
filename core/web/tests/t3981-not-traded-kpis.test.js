// T-3981 (live 17 Nov 2026, BANKEX): the KPI tiles of a chain not traded near the price say so. SIMULATED fixtures.
import {describe, expect, it} from 'vitest';
import {NOT_TRADED, optionsKpis, untradedNearPrice} from '../components/market-insight/options-model.js';
import * as F from './market-insight-fixtures.js';

describe('T-3981: a chain with no trading near the price does not state walls, puts vs calls or straddle', () => {
  const row = (strike, ce, pe) => ({strike, ce_oi: ce, pe_oi: pe, ce_ltp: 400, pe_ltp: 1200});
  const bankex = {...F.OI, symbol: 'BANKEX', atm_strike: 70300, spot_price: 70259,
    strike_comparison: [row(70000, 5460, 1320), row(70100, 0, 0), row(70200, 60, 0), row(70300, 0, 0), row(70400, 0, 0), row(70500, 1620, 0), row(71700, 0, 18000)]};
  it('BANKEX-like read: the four position tiles say not traded (old code: the walls, 1.12 and 215.4 as facts)', () => {
    expect(untradedNearPrice(bankex)).toBe(true);
    const kpis = optionsKpis({symbol: 'BANKEX', oiQuery: F.q(bankex)});
    for (const id of ['puts', 'calls', 'pcr', 'straddle']) {
      const k = kpis.find(x => x.id === id);
      expect(k.value).toBe('Not traded');
      expect(k.reason).toBe(NOT_TRADED);
    }
    expect(kpis.find(x => x.id === 'atm').value).toBe('70300');
  });
  it('a traded chain keeps its tiles', () => {
    expect(untradedNearPrice(F.OI)).toBe(false);
    expect(optionsKpis({symbol: 'NIFTY', oiQuery: F.q(F.OI)}).find(x => x.id === 'puts').value).toBe('24900');
  });
});
