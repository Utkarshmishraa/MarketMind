import { describe, expect, it } from 'vitest';

import { classifyAlert, rankAlerts, resolveAlertState } from '../lib/alert-decision.js';

const NOW = new Date('2026-08-01T18:30:00Z').getTime();

function alert(overrides = {}) {
  return {
    id: 1,
    symbol: 'TEST',
    signal: 'BUY',
    confidence: 0.81,
    severity: 'high',
    message: 'TEST: BUY. Trend: BULLISH',
    createdAt: '2026-08-01T18:05:00Z',
    ...overrides,
  };
}

describe('alert decision triage', () => {
  it('prioritizes a strong trend-aligned entry for investigation', () => {
    const result = classifyAlert(alert(), NOW);

    expect(result.key).toBe('investigate');
    expect(result.reason).toContain('Validate risk and fundamentals');
  });

  it('waits when an entry trigger lacks bullish trend confirmation', () => {
    const result = classifyAlert(alert({ message: 'TEST: BUY. Trend: SIDEWAYS' }), NOW);

    expect(result.key).toBe('wait');
    expect(result.reason).toContain('Wait rather than chase');
  });

  it('skips stale real-time alerts even when confidence was high', () => {
    const result = classifyAlert(alert({ createdAt: '2026-07-30T18:05:00Z' }), NOW);

    expect(result.key).toBe('skip');
    expect(result.reason).toContain('more than 24 hours old');
  });

  it('ranks immediate risk review ahead of waiting entry setups', () => {
    const ranked = rankAlerts([
      alert({ id: 1, signal: 'BUY', message: 'TEST: BUY. Trend: SIDEWAYS' }),
      alert({ id: 2, signal: 'BREAKDOWN', confidence: 0.86, severity: 'critical' }),
    ], NOW);

    expect(ranked.map((item) => item.alert.id)).toEqual([2, 1]);
    expect(ranked[0].decision.key).toBe('investigate');
  });

  it('keeps signal choices distinguishable through decision classification', () => {
    const ranked = rankAlerts([
      alert({ id: 1, signal: 'BUY', message: 'TEST: BUY. Trend: SIDEWAYS' }),
      alert({ id: 2, signal: 'BREAKOUT', message: 'TEST: BREAKOUT. Trend: BULLISH' }),
    ], NOW);

    expect(ranked.find((item) => item.alert.signal === 'BUY').decision.key).toBe('wait');
    expect(ranked.find((item) => item.alert.signal === 'BREAKOUT').decision.key).toBe('investigate');
  });

  it('downgrades an immutable alert when the current signal has changed', () => {
    const invalidated = alert({
      signal: 'BREAKOUT',
      confidence: 0.82,
      currentSignal: 'BUY WATCH',
      currentConfidence: 0.72,
      isInvalidated: true,
    });
    const result = classifyAlert(invalidated, NOW);
    const current = resolveAlertState(invalidated);

    expect(result.key).toBe('wait');
    expect(result.confidence).toBe(0.72);
    expect(result.reason).toContain('no longer current');
    expect(current).toMatchObject({
      signal: 'BUY WATCH',
      confidence: 0.72,
      historicalSignal: 'BREAKOUT',
      isInvalidated: true,
    });
  });
});
