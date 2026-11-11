// R11-15 (T-2710): the Options page (Questions and the cards it shows) builds rupees with the one money format
// (lib/ui-core/money.js), never by hand. Gains read as before; a loss gets the true minus.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {ottText} from '../components/market-insight/AtmSignalsTable.jsx';
import {crore} from '../components/market-insight/SmartMoneyTab.jsx';

const files = [
  '../components/market-insight/Questions.jsx',
  '../components/market-insight/AtmSignalsTable.jsx',
  '../components/market-insight/SmartMoneyTab.jsx',
];

describe('R11-15 one money format on the Options page', () => {
  for (const file of files) {
    it(`${file} has no hand-built rupee`, () => {
      const src = fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8');
      expect(src).not.toMatch(/₹\$\{/);
      expect(src).not.toMatch(/'₹'/);
    });
  }
  it('the OTT distance reads as before', () => {
    expect(ottText({opt_above_ott: true, opt_distance: 3.25})).toBe('▲ Option above its OTT (+₹3.25)');
    expect(ottText({opt_above_ott: true})).toBe('▲ Option above its OTT');
  });
  it('the crore flow keeps its sign, a loss with the true minus', () => {
    expect(crore(1.25)).toBe('+₹1.25 Cr');
    expect(crore(-0.5)).toBe('−₹0.50 Cr');
    expect(crore(null)).toBe('—');
  });
});
