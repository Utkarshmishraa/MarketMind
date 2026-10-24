import {describe, expect, it} from 'vitest';
import {calendarSummary, morningBriefView} from '../components/dashboard/morningBriefModel';

describe('T-1218 morning brief display mapping', () => {
  it('passes backend copy and Dashboard rows through with their freshness metadata', () => {
    const plan = {as_of: '2026-10-08T09:10:00+05:30', rebuilding: true,
      morning_brief: {bias: {value: 'RANGE'}, levels: {above: {text: 'above 10 -> next 12'}}}};
    const leaders = [{name: 'Banks', avg: 1.25}], laggards = [{name: 'IT', avg: -0.5}];
    const movers = {rising: [{symbol: 'A', move: 2}], falling: [{symbol: 'B', move: -1}]};
    const view = morningBriefView(plan, {leaders, laggards, movers, source: 'Dashboard quote fixture', asOf: '2026-10-08T09:09:00+05:30', stale: true});
    expect(view.brief).toBe(plan.morning_brief);
    expect(view.leaders).toBe(leaders);
    expect(view.laggards).toBe(laggards);
    expect(view.movers).toBe(movers);
    expect(view.dashboardSource).toBe('Dashboard quote fixture');
    expect(view.dashboardAsOf).toBe('2026-10-08T09:09:00+05:30');
    expect(view.dashboardStale).toBe(true);
    expect(view.planStale).toBe(true);
  });
  it('keeps absent plan data unavailable for the view to explain', () => {
    expect(morningBriefView(null).brief).toBeNull();
  });
  it('T-1077 gives an empty event list plain trader copy and keeps missing data unavailable', () => {
    expect(calendarSummary({items: [], reason: 'no entries for today in config/event_calendar.yaml'}))
      .toEqual({kind: 'empty', text: 'No market events listed for today'});
    expect(calendarSummary({items: null, reason: 'calendar read timed out'}))
      .toEqual({kind: 'unavailable', text: 'Not available (calendar read timed out)'});
    expect(calendarSummary({items: [{label: 'RBI policy'}]})).toEqual({kind: 'listed', text: ''});
  });
});
