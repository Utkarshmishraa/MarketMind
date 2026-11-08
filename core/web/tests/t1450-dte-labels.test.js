// T-1450 (left from T-878 / T-876): days to expiry read in words with the day kind named (old Desk card line:
// 'DTE 3 (calendar) · 2 trading', 'DTE UNAVAILABLE (...)').
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const timeLine = tf => M.cardFactLines({time_facts: tf}).find(l => /Time/.test(JSON.stringify(l)));
const text = l => JSON.stringify(l);

describe('T-1450 days to expiry in words', () => {
  it('names calendar and trading days, never the bare DTE code', () => {
    const l = text(timeLine({dte_calendar: 3, dte_trading: 2, fo_close_at: '15:30'}));
    expect(l).toContain('3 calendar days to expiry (2 trading days)');
    expect(l).not.toMatch(/\bDTE\b/);
    expect(text(timeLine({dte_calendar: 1, dte_trading: 1}))).toContain('1 calendar day to expiry (1 trading day)');
  });

  it('a missing expiry says why in words', () => {
    const l = text(timeLine({unavailable: {expiry: 'no expiry on the contract'}}));
    expect(l).toContain('days to expiry not available (no expiry on the contract)');
    expect(l).not.toMatch(/\bDTE\b|UNAVAILABLE \(no expiry/);
  });
});
