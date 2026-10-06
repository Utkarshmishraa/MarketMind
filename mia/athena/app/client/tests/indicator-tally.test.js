import { describe, it, expect } from 'vitest';
import { computeIndicatorTally } from '../lib/indicator-tally';

const base = { summary: { currentRsi: 25, currentMacdHist: 1.2, supertrend: 'bullish', lastClose: 110, ema200: 100, ema50: 105 }, strategies: [] };

describe('indicator tally (D-008)', () => {
  it('never emits STRONG BUY / confidence even when every factor is bullish', () => {
    const t = computeIndicatorTally(base, null);
    const text = JSON.stringify(t);
    expect(text).not.toMatch(/STRONG|confidence/i);
    expect(t.rating).toBe('Indicator tally: 5 of 5 bullish, 0 bearish, 0 neutral (rule-based, unproven)');
    expect(t.votes).toEqual({ BUY: 5, SELL: 0, HOLD: 0 });
  });

  it('does not default a missing win rate to 50 or weight by it', () => {
    const d = { ...base, strategies: [{ name: 'EMA cross', signals: [{ signal: 'BUY', date: '2026-10-01' }], backtest: {} }] };
    const t = computeIndicatorTally(d, null);
    const f = t.factors.find((x) => x.label === 'EMA cross');
    expect(f.note).toContain('no backtest win rate');
    expect(f.note).not.toContain('50');
    const withRate = computeIndicatorTally({ ...d, strategies: [{ ...d.strategies[0], backtest: { winRate: 90 } }] }, null);
    expect(withRate.votes).toEqual(t.votes);
    expect(withRate.factors.find((x) => x.label === 'EMA cross').note).toContain('unvalidated');
  });

  it('empty input says no indicators', () => {
    expect(computeIndicatorTally({ summary: {}, strategies: [] }, null).rating).toContain('no indicators available');
  });
});
