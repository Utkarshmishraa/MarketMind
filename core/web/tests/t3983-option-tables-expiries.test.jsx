// T-3983 (live 17 Nov 2026): SENSEX, BANKEX and NIFTY FPI 150 get their served expiries as chips. SIMULATED fixtures.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {TablesSection} from '../components/market-insight/InsightScreen.jsx';
import {servedExpiries} from '../components/market-insight/model.js';
import * as F from './market-insight-fixtures.js';

describe('T-3983: an index the catalogue lacks still gets its served expiries as chips', () => {
  const list = ['2026-11-19', '2026-11-26', '2026-12-03', '2026-12-10', '2026-12-17', '2026-12-24'];
  const sensex = {...F.CHAIN, symbol: 'SENSEX', expiry: '2026-11-19', expiry_list: [...list].reverse()};
  it('servedExpiries reads this index chain only', () => {
    expect(servedExpiries(sensex, 'SENSEX')).toEqual(list);
    expect(servedExpiries(sensex, 'BANKEX')).toEqual([]);
  });
  it('the tables header draws six expiry chips (old code: plain text "Expiry 19 Nov (nearest)")', () => {
    const none = () => null;
    const ctx = {symbol: 'SENSEX', data: {chain: F.q(sensex), catalogue: F.q(F.CONTRACT_FACTS)}, renderers: {chain: none, matrix: none, confluence: none}, actions: {}};
    const html = renderWithQuery(<TablesSection ctx={ctx} />);
    expect([...html.matchAll(/data-expiry="([^"]+)"/g)].map(m => m[1])).toEqual(list);
  });
});
