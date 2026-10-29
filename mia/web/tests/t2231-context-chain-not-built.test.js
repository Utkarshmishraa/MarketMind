// T-2231: market context for a stock market-data builds no option chain for (decisions market_context: reason
// CHAIN_NOT_SERVED) says that in words. Old code: no words for the code, and the server said NO_OPTION_DATA ("it has no
// option data") although RELIANCE options trade. SIMULATED values only.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const F = require('../lib/desk-logic/desk-format.js');

describe('the Market context card for a stock without a built chain', () => {
  it('says the option chain is not built, never that the stock has no option data', () => {
    const text = F.contextText('none', 'RELIANCE', 'CHAIN_NOT_SERVED');
    expect(text).toContain('the option chain is not built for this stock');
    expect(text).not.toContain('no option data');
    expect(text).not.toContain('CHAIN_NOT_SERVED');
    expect(F.contextText('none', 'NIFTY', 'NO_OPTION_DATA')).toContain('it has no option data for this symbol');
  });
});
