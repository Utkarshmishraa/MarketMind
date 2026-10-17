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


describe('signal calendar dates in India', () => {
  const now = Date.parse('2026-10-15T01:00:00+05:30');
  const factor = (date, at = now) => computeIndicatorTally({strategies: [
    {name: 'SIMULATED EMA cross', signals: [{signal: 'BUY', date}]},
  ]}, null, at).factors[0];

  it('calls a date-only signal today before UTC midnight without a clock-skew title', () => {
    expect(factor('2026-10-15').note).toContain('last signal today');
    expect(factor('2026-10-15').ageTitle).toBeUndefined();
  });
  it.each([['2026-10-14', 1], ['2026-10-13', 2], ['2026-09-30', 15]])(
    'counts %s in India calendar days', (date, days) => {
      expect(factor(date).note).toContain(`last signal ${days}d ago`);
      expect(factor(date).ageTitle).toBeUndefined();
    },
  );
  it('changes the date at India midnight, including month/year and leap-day boundaries', () => {
    expect(factor('2026-12-31', Date.parse('2027-01-01T00:01:00+05:30')).note).toContain('last signal 1d ago');
    expect(factor('2024-02-28', Date.parse('2024-03-01T00:01:00+05:30')).note).toContain('last signal 2d ago');
  });
  it('keeps full timestamp age and source clock-skew behaviour', () => {
    expect(factor('2026-10-14T01:00:00+05:30').note).toContain('last signal 1d ago');
    expect(factor('2026-10-15T01:00:06+05:30')).toMatchObject({
      note: 'last signal 0 s ago · no backtest win rate', ageTitle: 'source clock ahead of this PC by 6 s',
    });
  });
  it.each(['2026-02-30', '2026-10-16', '', null])('does not invent an age for %s', date => {
    expect(factor(date).note).toContain('last signal date unknown');
    expect(factor(date).ageTitle).toBeUndefined();
  });
});
