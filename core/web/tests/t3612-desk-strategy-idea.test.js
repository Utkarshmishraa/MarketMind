// T-3612 (owner 14 Nov 2026): the Desk shows a ready multi-leg setup as a "Strategy idea" row (served by
// core/ideas/desk_view.py strategy_row): owner 16 Nov 2026, it sits under Strategies and hedges and its case is titled
// "What could go wrong". Fails on the old code: the group `strategy` had no kind of its own and the case read "What fires it".
import {describe, expect, it} from 'vitest';
import {caseView, rowLines} from '../components/desk/desk-view-model';
import {rowKind} from '../components/desk/kinds';

const row = {key: 'alert:abc', band: 'watch', group: 'strategy', kind: 'strategy',
  label: 'Strategy idea · NIFTY iron condor', status: 'Not certified',
  lines: ['Sell 1 lot 23,700 PE at ₹40.10 (lot 75)', 'Fits your budget: Yes. Advisory only.'],
  case: {why: ['If NIFTY ends outside the breakevens at expiry, you lose up to the max loss.'],
    levels: [{key: 'be1', name: 'Breakeven', value: '23,640.00', sub: 'at expiry'}], chart: {symbol: 'NIFTY'}}};

describe('T-3612 Desk Strategy idea row', () => {
  it('is a Strategies and hedges row with its served lines', () => {
    expect(rowKind(row)).toBe('strategies');
    expect(rowLines(row)).toEqual(row.lines);
  });
  it('titles its case what could go wrong and keeps the breakevens', () => {
    const view = caseView(row);
    expect(view.whyTitle).toBe('What could go wrong');
    expect(view.why[0]).toMatch(/^If NIFTY ends outside/);
    expect(view.levels.map(l => l.name)).toEqual(['Breakeven']);
  });
});
