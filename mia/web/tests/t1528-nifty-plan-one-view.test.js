// T-1528: the day's NIFTY plan reads the same on the Dashboard and in the Desk's NIFTY drawer. Old code: two builders
// that had drifted - an approved plan read "approved" on the Dashboard and "Approved" on the Desk, a bias 45 s stale read
// "STALE · 45 s" on the Dashboard and "STALE · 0 min" on the Desk. T-2507: the Dashboard says the bias as its Market
// trend KPI (model.js marketTrend), the plan card the levels. SIMULATED fixture, fixed clock.
import {describe, expect, it} from 'vitest';
import {niftyPlanView} from '../components/dashboard/NiftyPlanCard.jsx';
import {marketTrend} from '../components/dashboard/model.js';
import {dashboardKpis} from '../components/dashboard/template.js';
import {planLevels, planSide} from '../lib/ui-core/nifty-plan.js';

const NOW = Date.parse('2026-10-26T11:00:00+05:30');
const plan = (status, staleAgoS) => ({
  bias: {value: 'TREND_UP', as_of: new Date(NOW - staleAgoS * 1000).toISOString(), stale: staleAgoS > 0},
  today: {status, set_at_ist: '09:30', window_closes_ist: '10:15', levels: {bullish_above: 25210.5, bearish_below: 25080}},
  history: [{session: '2026-10-23', set_at_ist: '09:30', status: 'APPROVED', levels: {bullish_above: 25120, bearish_below: 24990}},
    {session: '2026-10-22', set_at_ist: '09:30', status: 'LAPSED', window_closes_ist: '10:15', levels: {}}],
});

describe('one NIFTY plan view (Dashboard; the Desk links to it)', () => {
  it.each([['PENDING', 0], ['APPROVED', 45], ['LAPSED', 7300], ['REJECTED', 200]])('status %s, bias stale %i s', (status, ago) => {
    const web = niftyPlanView(plan(status, ago));
    const trend = marketTrend({session_plan: plan(status, ago)}, NOW);
    const WORDS = {PENDING: 'window open until 10:15', APPROVED: 'approved', LAPSED: 'window closed 10:15', REJECTED: 'rejected'};
    expect(web.status).toBe(WORDS[status]);
    expect(Boolean(trend.stale)).toBe(ago > 0);
    expect(web.history.map(h => h.status)).toEqual(['approved', 'closed 10:15']);
  });

  it('the words themselves: lower case status, whole-minute stale age', () => {
    expect(niftyPlanView(plan('APPROVED', 45))).toMatchObject({status: 'approved'});
    expect(marketTrend({session_plan: plan('APPROVED', 45)}, NOW)).toMatchObject({value: 'Trend up', stale: 'STALE · 1 min'});
    expect(niftyPlanView(plan('LAPSED', 7300)).status).toBe('window closed 10:15');
  });

  // T-2522 (live 31 Oct: "RANGE" on the Dashboard): every trend code the regime owner sends reads as a word; a code with
  // no word reads "Not known" and the drawer's reason names it. Old code: plain('RANGE') kept "RANGE".
  it.each([['TREND_UP', 'Trend up'], ['TREND_DOWN', 'Trend down'], ['RANGE', 'Sideways']])('trend %s reads %s', (code, word) => {
    const t = marketTrend({session_plan: {bias: {value: code, as_of: '2026-10-26T09:00:00+05:30', stale: false}}}, NOW);
    expect(t).toMatchObject({value: word});
    expect(t.reason).toBeUndefined();
  });
  it('an unknown trend code reads Not known, with the code only in the reason', () => {
    const t = marketTrend({session_plan: {bias: {value: 'CHOPPY', as_of: '2026-10-26T09:00:00+05:30', stale: false}}}, NOW);
    expect(t.value).toBe('Not known');
    expect(t.reason).toContain('CHOPPY');
    const kpi = dashboardKpis({trend: t}).find(k => k.id === 'trend');
    expect(kpi).toMatchObject({value: 'Not known', reason: t.reason});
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
