// R11-13 (T-2708): carry words and the strategy register build rupees with the one money format (lib/ui-core/money.js),
// never by hand.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import carry from '../lib/carry-words.js';
import {backtestView} from '../lib/strategy-register.js';

const files = ['../lib/carry-words.js', '../lib/strategy-register.js'];

describe('R11-13 one money format in carry words and the strategy register', () => {
  for (const file of files) {
    it(`${file} has no hand-built rupee`, () => {
      const src = fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8');
      expect(src).not.toMatch(/₹\$\{/);
      expect(src).not.toMatch(/toLocaleString\('en-IN'\)/);
    });
  }
  it('the texts read as before, a loss with the true minus', () => {
    const tf = cost => ({plan_exit_applies: false, carry: {expiry_kind: 'MONTHLY', expiry: '2026-11-24', holding_cost_rupees_per_lot_day: cost}});
    expect(carry.carryWords(tf(1234.4)).cost).toBe('Holding cost ≈ ₹1,234 per lot per day (time decay, approximate)');
    const v = backtestView({state: 'OK', sides: [{side: 'LONG', trades: 30, expectancy_rs: -14.25, certification: 'NOT_CERTIFIED'}]});
    expect(v.sides[0].line).toBe('30 modelled trades · −₹14.3 per trade after costs');
  });
});
