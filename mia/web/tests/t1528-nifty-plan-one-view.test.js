// T-1528: the day's NIFTY plan reads the same on the Dashboard and in the Desk's NIFTY drawer. Old code: two builders
// that had drifted - an approved plan read "approved" on the Dashboard and "Approved" on the Desk, a bias 45 s stale read
// "STALE · 45 s" on the Dashboard and "STALE · 0 min" on the Desk. T-2507: the Dashboard says the bias as its Market
// trend KPI (model.js marketTrend), the plan card the levels. SIMULATED fixture, fixed clock.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {niftyPlanView} from '../components/dashboard/NiftyPlanCard.jsx';
import {marketTrend} from '../components/dashboard/model.js';
import {planLevels, planSide} from '../lib/ui-core/nifty-plan.js';

const W = createRequire(import.meta.url)('../lib/desk-logic/desk-watch.js');
const NOW = Date.parse('2026-10-26T11:00:00+05:30');
const plan = (status, staleAgoS) => ({
  bias: {value: 'TREND_UP', as_of: new Date(NOW - staleAgoS * 1000).toISOString(), stale: staleAgoS > 0},
  today: {status, set_at_ist: '09:30', window_closes_ist: '10:15', levels: {bullish_above: 25210.5, bearish_below: 25080}},
  history: [{session: '2026-10-23', set_at_ist: '09:30', status: 'APPROVED', levels: {bullish_above: 25120, bearish_below: 24990}},
    {session: '2026-10-22', set_at_ist: '09:30', status: 'LAPSED', window_closes_ist: '10:15', levels: {}}],
});

describe('one NIFTY plan view for Dashboard and Desk', () => {
  it.each([['PENDING', 0], ['APPROVED', 45], ['LAPSED', 7300], ['REJECTED', 200]])('status %s, bias stale %i s', (status, ago) => {
    const web = niftyPlanView(plan(status, ago));
    const trend = marketTrend({session_plan: plan(status, ago)}, NOW);
    const desk = W.sessionPlanView(plan(status, ago), NOW);
    expect(desk.status).toBe(web.status);
    if (trend.stale) expect(desk.rows[0][1].endsWith(` · ${trend.stale}`)).toBe(true);
    else expect(desk.rows[0][1]).not.toContain('STALE');
    expect(desk.history.map(h => h.split(' · ').at(-1))).toEqual(web.history.map(h => h.status));
  });

  it('the words themselves: lower case status, whole-minute stale age', () => {
    expect(niftyPlanView(plan('APPROVED', 45))).toMatchObject({status: 'approved'});
    expect(marketTrend({session_plan: plan('APPROVED', 45)}, NOW)).toMatchObject({value: 'Trend up', stale: 'STALE · 1 min'});
    expect(W.sessionPlanView(plan('LAPSED', 7300), NOW).status).toBe('window closed 10:15');
  });

  // T-2507 (design 8.1): one reader of the plan's two levels for the Dashboard card and the Desk's "Against the plan"
  it('reads the two levels once and says where NIFTY is against them', () => {
    const levels = planLevels(plan('APPROVED', 0).today);
    expect(levels).toEqual({above: 25210.5, below: 25080});
    expect([25300, 25000, 25150, null].map(p => planSide(levels, p))).toEqual(['above', 'below', 'between', null]);
    expect(planLevels({levels: {}})).toBeNull();
    expect(niftyPlanView(plan('APPROVED', 0), 25300)).toMatchObject({side: 'above', where: 'NIFTY is above the bullish level'});
    expect(niftyPlanView(plan('APPROVED', 0)).where).toBe('');
  });
});
