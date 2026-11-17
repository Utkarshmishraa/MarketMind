// T-3985 (live 17 Nov 2026, 1920 px): the strike OI chart's ±15 / ±20 buttons draw what they say.
import {describe, expect, it} from 'vitest';
import {STRIKE_COL_W, fitRange, strikeColWidth} from '../components/market-insight/OiAnalyticsTab.jsx';

describe('T-3985: ±15 and ±20 draw what they say on a wide screen', () => {
  it('a 820 px half-width chart (1920 px screen) fits ±20 = 41 strikes (old code: ±11)', () => {
    expect(fitRange(20, 820)).toBe(20);
    expect(fitRange(15, 820)).toBe(15);
    expect(41 * strikeColWidth(20, 820) + 20).toBeLessThanOrEqual(820);
    expect(fitRange(20, 1800)).toBe(20);
  });
  it('wide boxes keep the full column; unmeasured boxes too', () => {
    expect(strikeColWidth(10, 2000)).toBe(STRIKE_COL_W);
    expect(strikeColWidth(20, null)).toBe(STRIKE_COL_W);
  });
});
