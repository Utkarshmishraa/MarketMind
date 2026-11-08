// T-1528 / T-2507: the Dashboard says the morning brief's bias as its Market trend KPI (model.js marketTrend), with the
// shared whole-minute stale words. SIMULATED fixture, fixed clock.
import {describe, expect, it} from 'vitest';
import {marketTrend} from '../components/dashboard/model.js';
import {dashboardKpis} from '../components/dashboard/template.js';

const NOW = Date.parse('2026-10-26T11:00:00+05:30');
const brief = (value, staleAgoS) => ({morning_brief: {bias: {value, as_of: new Date(NOW - staleAgoS * 1000).toISOString(), stale: staleAgoS > 0}}});

describe('the Market trend KPI', () => {
  it('whole-minute stale age, and a fresh reading says no age', () => {
    expect(marketTrend(brief('TREND_UP', 45), NOW)).toMatchObject({value: 'Trend up', stale: 'STALE · 1 min'});
    expect(marketTrend(brief('TREND_UP', 0), NOW).stale).toBe('');
    expect(marketTrend({}, NOW)).toMatchObject({value: null, reason: 'the pre-market plan has no market trend reading'});
  });

  // T-2522 (live 31 Oct: "RANGE" on the Dashboard): every trend code the regime owner sends reads as a word; a code with
  // no word reads "Not known" and the drawer's reason names it. Old code: plain('RANGE') kept "RANGE".
  it.each([['TREND_UP', 'Trend up'], ['TREND_DOWN', 'Trend down'], ['RANGE', 'Sideways']])('trend %s reads %s', (code, word) => {
    const t = marketTrend(brief(code, 0), NOW);
    expect(t).toMatchObject({value: word});
    expect(t.reason).toBeUndefined();
  });
  it('an unknown trend code reads Not known, with the code only in the reason', () => {
    const t = marketTrend(brief('CHOPPY', 0), NOW);
    expect(t.value).toBe('Not known');
    expect(t.reason).toContain('CHOPPY');
    const kpi = dashboardKpis({trend: t}).find(k => k.id === 'trend');
    expect(kpi).toMatchObject({value: 'Not known', reason: t.reason});
  });
  it('reads the morning brief only (the 09:30 NIFTY plan is retired)', () => {
    expect(marketTrend({session_plan: {bias: {value: 'TREND_UP', stale: false}}}, NOW).value).toBeNull();
  });
});
