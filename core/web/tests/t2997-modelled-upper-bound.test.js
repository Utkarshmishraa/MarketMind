// T-2997 (6 Nov 2026 option pricing benchmark): a backtest figure from MODELLED option prices is an upper bound of the
// recorded prices (recorded prices lost ₹180 more per trade). The server sends the words (backtest/model_bound.py, one
// config value) as `upper_bound` on a family row and on the gate verdict / held figures; the Backtest board rows and
// the Desk's Past results chip and held line show them; a real-price row shows none. Fails on the old code (no label).
// SIMULATED rows and payloads.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {familyRows, recentOnlyRows} from '../components/backtesting/families-board';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const WORDS = 'Modelled option prices: an upper bound (recorded prices lost ₹180 more per trade, likely ₹94 to ₹261)';
const BOUND = {state: 'UPPER_BOUND', text: WORDS};

describe('T-2997 modelled figures are labelled an upper bound', () => {
  it('Backtest board: the modelled row carries the words, the real-price row none', () => {
    const rows = familyRows({families: [
      {family: 'STAGED_BREAKOUT', side: 'CE', trades: 600, expectancy_rs: 40, certification: 'NOT_CERTIFIED', upper_bound: BOUND},
      {family: 'INTRADAY_BREAKOUT', side: 'CE', trades: 80, expectancy_rs: 20, certification: 'NOT_CERTIFIED', upper_bound: null}]});
    const by = Object.fromEntries(rows.map(r => [r.family, r]));
    expect(by.STAGED_BREAKOUT.bound).toBe(WORDS);
    expect(by.INTRADAY_BREAKOUT.bound).toBeNull();
    const recent = recentOnlyRows({recent_only_families: [{family: 'INTRADAY_BREAKDOWN', side: 'PE', trades: 162, sessions: 15,
      expectancy_rs: 60, certification: 'NOT_CERTIFIED', upper_bound: BOUND}]});
    expect(recent[0].bound).toBe(WORDS);
  });
});
