// T-3811 (owner live pass 17 Nov 2026: History "Your trades YOUR FILLS"): the day review's "Your trades" part says where
// its figures come from in words, never a caps tag. Fails on the old code: the tag was 'YOUR FILLS'. Fixed SIMULATED
// day-review answer (GET /personal/day-review shape); no network, no clock.
import {describe, expect, it} from 'vitest';
import deskDay from '../lib/desk-logic/desk-day.js';

const BODY = {date: '2026-11-16', as_of: '2026-11-16T16:00:00+05:30', label: 'Facts, not advice',
  yours: {trades: 21, wins: 6, losses: 15, net: -179363.65, weak_entries: 2, flips: 1,
    by_underlying: [{underlying: 'NIFTY', trades: 14, net: -170000}]},
  mia: {ideas_alerted: 9, t1_before_stop: 4, stopped: 3, open: 2, net_after_costs: 1200, label: 'SIMULATED', source: 'paper'},
  overlap: [], facts: [], unavailable: []};

describe('T-3811 the day review names its source in words', () => {
  it('your trades say they come from your Kite fills; the paper side keeps its simulated label', () => {
    const view = deskDay.dayReviewView(BODY);
    expect(view.yours.tag).toBe('from your Kite fills');
    expect(view.yours.tag).not.toMatch(/^[A-Z ]+$/);
    expect(view.mia.tag).toBe('SIMULATED · PAPER');
    expect(view.yours.rows.find(r => r.k === 'Trades').v).toBe('21');
  });
  it('a missing part keeps its reason, never a figure', () => {
    const view = deskDay.dayReviewView({...BODY, yours: null, unavailable: [{part: 'your trades', reason: 'fills not read'}]});
    expect(view.yours).toMatchObject({tag: 'from your Kite fills', unavailable: 'fills not read', rows: []});
  });
});
