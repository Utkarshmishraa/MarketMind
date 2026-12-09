// The contract display-name parity (web half). A contract's name has two implementations: Python
// shared.contracts.kite_names (kite_display_name, contract_name, short_contract) and the web's (lib/personal-trades
// kiteDisplayName and contractName, components/trades/trades-words contractWords). Both run ONE list of cases,
// KITE_NAME_CASES (tests/fixtures/kite-name-cases.json); the Python half is core/ideas/tests/test_t4309_kite_name_parity.py.
// A case one side cannot meet is a drift to fix, never a case to drop. Pure; no clock, no network.
import {describe, expect, it} from 'vitest';
import {contractName, kiteDisplayName} from '../lib/personal-trades';
import {displayContract} from '../components/alerts-global/surfaces.js';
import {contractWords} from '../components/trades/trades-words.js';
import cases from './fixtures/kite-name-cases.json';

const KITE_NAME_CASES = cases.KITE_NAME_CASES;

describe('one list of contract-name cases, run by Python and by the web', () => {
  it('the list is not empty and each part has cases', () => {
    expect(KITE_NAME_CASES.display.length).toBeGreaterThan(20);
    expect(KITE_NAME_CASES.contract.length).toBeGreaterThan(8);
    expect(KITE_NAME_CASES.short.length).toBeGreaterThan(4);
  });
  it.each(KITE_NAME_CASES.display.map(c => [JSON.stringify(c.in), c]))('kiteDisplayName %s', (_, c) => {
    expect(kiteDisplayName(c.in)).toBe(c.out);
  });
  it.each(KITE_NAME_CASES.contract.map(c => [`${c.tradingsymbol}|${c.display ?? ''}`, c]))('contractName %s', (_, c) => {
    expect(contractName(c.tradingsymbol, c.underlying, c.display)).toBe(c.out);
  });
  it.each(KITE_NAME_CASES.short.map(c => [c.in, c]))('contractWords %s', (_, c) => {
    expect(contractWords(c.in)).toBe(c.out);
  });
  it('the alert surfaces name a contract with the same one rule', () => {
    for (const c of KITE_NAME_CASES.contract.filter(x => x.tradingsymbol && !x.display)) {
      expect(displayContract(c.tradingsymbol)).toBe(c.out);
    }
    expect(displayContract('')).toBe('');
  });
  it('T-4261: a future of Bank NIFTY reads the same on Trades and Charts', () => {
    expect(contractWords('BANKNIFTY JAN FUT')).toBe('Bank NIFTY Jan future');
    expect(contractWords('NIFTY JAN FUT')).toBe('NIFTY Jan future');
  });
});
