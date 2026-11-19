// T-3761 / T-3762 (the day-type call on Home): the words of GET /api/ideas/day-type in the Trade ideas card. Behaviour and words, not pixels;
// SIMULATED counts. Fails on the old code: there was no day-type read, block or model.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {dayTypeView} from '../components/dashboard/day-type-model.js';
import {deskCard} from '../components/dashboard/pickCards.jsx';
import {screenGuardHits} from '../lib/plain-words';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const RECORD = ['trend-up: right 61% of 80 calls; it is 22% of all days', 'range: right 60% of 20 calls; it is 55% of all days', 'reversal: right 50% of 10 calls; it is 8% of all days',
  'trend-down: right 40% of 5 calls; it is 10% of all days'];
const BASE = {title: 'Day type call by 10:15', label: 'RESEARCH / UNCALIBRATED: counts on our own recorded index history', call_at: '10:15',
  record: RECORD.map(line => ({line})), sample: {scored_sessions: 900, scored_from: '2017-01-02', scored_to: '2024-06-28', no_call: 700}};

describe('the day-type call block', () => {
  it('says the call with its record beside the base rate, and how many sessions the record was scored on, years only', () => {
    const v = dayTypeView({...BASE, state: 'CALLED', today: {call: 'TREND_UP', words: 'a trend-up day: after days that opened flat, it followed 60% of 40 times, against 20% of all days', bucket: 'opened flat, first hour up'}});
    expect(v.head).toBe('Called: a trend-up day: after days that opened flat, it followed 60% of 40 times, against 20% of all days');
    expect(v.record).toHaveLength(3);                                           // three lines at most on Home
    expect(v.record[0]).toContain('right 61% of 80 calls; it is 22% of all days');
    expect(v.scored).toBe('Scored on 900 past sessions (2017 to 2024); 700 of them had no call.');
    expect(v.label).toMatch(/^Research, not yet calibrated: counts/);        // the label in plain words
  });

  it('T-4258: a model that never made a call on any past session says so, not "1556 of them had no call"', () => {
    const never = dayTypeView({...BASE, state: 'WAITING', record: [], sample: {scored_sessions: 1556, scored_from: '2018-01-01', scored_to: '2024-04-25', days: 1556, no_call: 1556}});
    expect(never.scored).toBe('This model has not made a call on any past session yet.');
    expect(never.scored).not.toMatch(/1556/);
    const some = dayTypeView({...BASE, state: 'WAITING', sample: {scored_sessions: 1556, scored_from: '2018-01-01', scored_to: '2024-04-25', days: 1556, no_call: 1500}});
    expect(some.scored).toBe('Scored on 1556 past sessions (2018 to 2024); 1500 of them had no call.');
  });

  it('says no call with the reason, waits before the call time, and states a table not built yet', () => {
    const none = dayTypeView({...BASE, state: 'NO_CALL', today: {call: null, reason: 'no call: the table was last built through 2026-11-17, not yesterday\'s close'}});
    expect(none.head).toBe('No call today');
    expect(none.lines[0]).toBe("no call: the table was last built through Tue 17 Nov, not yesterday's close");   // a day in words, never 2026-11-17
    expect(dayTypeView({...BASE, state: 'WAITING', note: 'The call is made at 10:15, after the first hour.'}).head).toBe('Call comes at 10:15');
    expect(dayTypeView({state: 'UNAVAILABLE', note: 'The day-type table has not been built yet.', record: []}).head).toBe('Not built yet');
    expect(dayTypeView(null)).toBeNull();
  });

  it('draws inside the Trade ideas card only once the read has answered, and the screen text carries no code or ISO date', () => {
    const body = {...BASE, state: 'NO_CALL', today: {call: null, reason: 'no call: only 12 earlier days like this (needs 30)', bucket: 'opened flat, first hour quiet'}};
    const withBlock = renderToStaticMarkup(deskCard({desk: {count: 0}, dayType: body}).body);
    expect(withBlock).toContain('home-day-type');
    expect(text(withBlock)).toContain('Day type call by 10:15 · No call today');
    expect(screenGuardHits(text(withBlock))).toEqual([]);
    expect(renderToStaticMarkup(deskCard({desk: {count: 0}}).body)).not.toContain('home-day-type');
  });
});
