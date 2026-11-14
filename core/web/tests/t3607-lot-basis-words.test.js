// T-3607: a backtest example scaled by the dated NSE lot (fo_lots.json) names that basis in plain words; before, the
// two bhavcopy bases read "lot basis not recorded in this run". Fixture rows only (SIMULATED).
import {describe, expect, it} from 'vitest';
import {lotWords} from '../components/backtesting/model.js';

describe('lot basis words', () => {
  it('names the dated NSE lot bases and keeps today’s lot labelled', () => {
    expect(lotWords({lot_size: 1250, lot_size_basis: 'NSE_FO_BHAVCOPY_LOT'})).toBe('Lot 1,250 · NSE lot of that contract on that day');
    expect(lotWords({lot_size: 500, lot_size_basis: 'NSE_FO_BHAVCOPY_LOT_NEAREST_EXPIRY'}))
      .toBe('Lot 500 · NSE lot of the nearest listed expiry on that day');
    expect(lotWords({lot_size: 500, lot_size_basis: 'CURRENT_CATALOGUE'})).toBe('Lot 500 · today’s lot (no historical lot on record)');
  });
});
