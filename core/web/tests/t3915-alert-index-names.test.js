// T-3915 (live 19 Nov 2026): the alert rail, the tab flash and the notice named an index option by its exchange root
// ('MIDCPNIFTY NOV 14375 CE', 'NIFTYNXT50 ...') while the Ideas cards said 'Midcap NIFTY ...'. One display name: the index's
// plain name (lib/indices traderName, the mirror of kite_names.trader_name) through surfaces.js displayContract.
// Fails on the old code: displayContract returned the exchange root. SIMULATED names; no browser.
import {describe, expect, it} from 'vitest';
import {traderName} from '../lib/indices.js';
import {criticalTitle, displayContract, effectContractName} from '../components/alerts-global/surfaces.js';

describe('T-3915: an index option is named by the index as a trader says it', () => {
  it('traderName says the index root as its plain name and leaves everything else as it is', () => {
    expect(traderName('MIDCPNIFTY NOV 14375 CE')).toBe('Midcap NIFTY NOV 14375 CE');
    expect(traderName('NIFTYNXT50 DEC 72100 CE')).toBe('NIFTY Next 50 DEC 72100 CE');
    expect(traderName('BANKNIFTY DEC 62300 CE')).toBe('Bank NIFTY DEC 62300 CE');
    expect(traderName('NIFTY 17th w NOV 25300 CE')).toBe('NIFTY 17th w NOV 25300 CE');
    expect(traderName('SENSEX 3rd w DEC 82500 CE')).toBe('SENSEX 3rd w DEC 82500 CE');
    expect(traderName('IREDA NOV 150 CE')).toBe('IREDA NOV 150 CE');
    expect(traderName(null)).toBe(null);
  });
  it('the alert surfaces use it', () => {
    expect(displayContract('MIDCPNIFTY26NOV14375CE')).toBe('Midcap NIFTY NOV 14375 CE');
    expect(displayContract('NIFTY26N1725300CE')).toBe('NIFTY 17th w NOV 25300 CE');
    expect(effectContractName({tradingsymbol: 'BANKNIFTY26DEC62300CE'})).toBe('Bank NIFTY DEC 62300 CE');
    expect(criticalTitle({label: 'Trailing stop reached', contract: 'MIDCPNIFTY26NOV14375CE'}))
      .toBe('(!) Trailing stop reached · Midcap NIFTY NOV 14375 CE');
  });
});
