// T-2887 (live 5 Nov 09:47, MUTHOOTFIN26NOV2850CE): the Desk option card stated a backtest cell of ONE past trade as fact
// ("+₹2,062/lot after costs · 1 trades", "T1 0% vs break-even 48%"). Below the T-935 floor (desk-format-core.js btTooFew,
// the one rule) the Past results chip and the held line say "too few trades to judge (n=N)" with the count, never the
// rupee figure or the rate. Fails on the old code (the chip and the line printed both). SIMULATED payloads.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const F = require('../lib/desk-logic/desk-format.js');
const CORE = require('../lib/desk-logic/desk-format-core.js');

const one = {payload: {family: 'STAGED_BREAKOUT', backtest_gate: {expectancy: 2062, n: 1, as_of: '2026-11-04'},
  backtest_hold: {figures: {n: 1, t1_rate: 0, break_even_t1_rate: 0.48, expectancy: 2062, stressed_expectancy: 1900, as_of: '2026-11-04'}}}};

describe('T-2887 too few trades to judge on a Desk card', () => {
  it('the Past results chip says too few trades with the count, not the rupee figure', () => {
    const p = M.pastResults(one);
    expect(p.text).toBe('Past results: too few trades to judge (n=1) · to Wed 4 Nov');
    expect(p.text).not.toMatch(/₹|2,062/);
    expect(p.net).toBeNull();
    expect(p.trades).toBe(1);
  });
  it('the held line says too few trades, no T1 rate or expectancy', () => {
    const line = M.backtestHoldLine(one);
    expect(line).toContain('too few trades to judge (n=1)');
    expect(line).not.toMatch(/T1 \d|expectancy|₹/);
  });
  it('at and above the floor the figures are shown as before', () => {
    const many = {payload: {backtest_gate: {expectancy: -186, n: 1240, as_of: '2026-10-27'}}};
    expect(M.pastResults(many).text).toBe('Past results −₹186/lot after costs · 1,240 trades · to Tue 27 Oct');
    expect(M.pastResults({payload: {backtest_gate: {expectancy: 50, n: 20}}}).text).toContain('₹50/lot after costs');
  });
  it('one rule: desk-format re-exports the core floor, never a copy', () => {
    expect(F.btTooFew).toBe(CORE.btTooFew);
    expect(CORE.btTooFew({n: 19})).toBe(true);
    expect(CORE.btTooFew({n: 29, baseline: {min_n: 30}})).toBe(true);
    expect(CORE.btTooFew({n: 20})).toBe(false);
  });
});
