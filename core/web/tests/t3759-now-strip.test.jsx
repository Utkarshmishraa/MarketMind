// T-3759 (Now strip of Home, first slice): the rows follow the session phase, each one question with its one-line answer,
// built only from reads the page already holds. Phases come from the served schedule (fixed values here, no clock);
// the figures are SIMULATED. Fails on the old code: there was no strip.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {nowRows, sessionStage} from '../components/dashboard/now-strip';
import {nowCard} from '../components/dashboard/NowCard.jsx';
import {screenGuardHits} from '../lib/plain-words';

const TIMES = {open: 9 * 60 + 15, cmClose: 15 * 60 + 15};
const phase = (id, minutes) => ({id, minutes, date: '2026-11-20', times: TIMES});
const HHMM = (h, m) => h * 60 + m;
const NIFTY = {open: 25_400, last: 25_460, previous_close: 25_350, timestamp: '2026-11-20T10:30:00+05:30'};
const view = (ph, extra = {}) => ({
  phase: ph, nifty: NIFTY, gift: {status: 'OK', implied_gap_pct: -0.12, range_pct: [-0.5, 0.2], summary: {mean_abs_error_pct: 0.4, sessions: 27}},
  gap: {value: 0.28, text: '▲ +0.28% · as of 09:16:02'}, trend: {value: 'Trend up', read: 'NIFTY 50, live reading at 10:30', facts: ['Price above the day\'s average traded price'], pullback: '', other: null},
  events: {detail: 'From the official calendars', groups: [{when: 'Today', items: [{label: 'x'}]}], nextListed: {when: 'Today', text: 'Board meetings (F&O stocks): INDIANB', more: 1}},
  ...extra,
});

describe('T-3759 the stage of the session, from the served phase', () => {
  it.each([
    ['EARLY', HHMM(8, 0), 'pre-open'], ['PREOPEN', HHMM(9, 5), 'pre-open'],
    ['SESSION', HHMM(9, 20), 'open'], ['SESSION', HHMM(9, 29), 'open'], ['SESSION', HHMM(9, 30), 'first-hour'], ['SESSION', HHMM(10, 14), 'first-hour'],
    ['SESSION', HHMM(10, 15), 'midday'], ['SESSION', HHMM(14, 14), 'midday'], ['SESSION', HHMM(14, 15), 'last-hour'], ['SESSION', HHMM(15, 10), 'last-hour'],
    ['AUCTION', HHMM(15, 20), 'close'], ['POSTAUCTION', HHMM(15, 36), 'close'], ['CLOSED', HHMM(17, 0), 'overnight'], ['WEEKEND', 0, 'overnight'], ['HOLIDAY', 0, 'overnight'],
  ])('%s at minute %i is %s', (id, minutes, stage) => expect(sessionStage(phase(id, minutes))).toBe(stage));

  it('a phase the schedule cannot say gives no stage and no card (never a guess)', () => {
    for (const ph of [{id: 'UNAVAILABLE'}, {id: 'UNVERIFIED'}, {id: 'SESSION', minutes: 600}, null]) expect(sessionStage(ph)).toBeNull();
    expect(nowCard(view({id: 'UNAVAILABLE'}))).toBeNull();
  });
});

describe('T-3759 the rows of each stage', () => {
  const keys = ph => nowRows(view(ph)).rows.map(r => r.key);
  it('before the open: how it will open (the GIFT NIFTY estimate), what is on, which way it leans', () => {
    expect(keys(phase('PREOPEN', HHMM(9, 5)))).toEqual(['open-gift', 'events', 'trend']);
    const first = nowRows(view(phase('PREOPEN', HHMM(9, 5)))).rows[0];
    expect(first).toMatchObject({question: 'How will it open?'});
    expect(first.sentence).toMatch(/GIFT NIFTY points to an opening near/);
  });
  it('the open: the gap and the day so far; the first hour: the day, the lean, what is on', () => {
    expect(keys(phase('SESSION', HHMM(9, 20)))).toEqual(['open-gift', 'day', 'trend']);
    expect(keys(phase('SESSION', HHMM(9, 45)))).toEqual(['day', 'trend', 'events']);
  });
  it('without the estimate the open row is the gap, said as it was (never an estimate dressed as a fact)', () => {
    const r = nowRows(view(phase('SESSION', HHMM(9, 20)), {gift: null})).rows[0];
    expect(r).toMatchObject({key: 'open-gap', question: 'How did it open?'});
    expect(r.sentence).toContain('0.28%');
  });
  it('midday adds "what changed" only when the trend read serves a pull-back line; the facts it rests on are said', () => {
    expect(keys(phase('SESSION', HHMM(12, 0)))).toEqual(['day', 'trend', 'events']);
    const pulled = nowRows(view(phase('SESSION', HHMM(12, 0)), {trend: {value: 'Trend up', read: 'NIFTY 50, live reading', facts: ['Supertrend points up'], pullback: 'Pulling back: 47 points under the day\'s high 25,501 (12:00)', other: null}}));
    expect(pulled.rows.map(r => r.key)).toEqual(['day', 'trend', 'pullback', 'events']);
    expect(pulled.rows[1].sentence).toContain('Supertrend points up');
    expect(pulled.rows[2].short).toBe('Pulling back');
  });
  it('the close and the evening: the day so far, then what is on next session and the next open', () => {
    expect(keys(phase('AUCTION', HHMM(15, 20)))).toEqual(['day', 'trend']);
    const night = nowRows(view(phase('CLOSED', HHMM(18, 0))));
    expect(night.rows.map(r => r.key)).toEqual(['events', 'open-gift']);
    expect(night.rows[0].question).toBe('What is on next session?');
    expect(night.title).toBe('Tonight and tomorrow');
  });
  it('overnight with no estimate says nothing about an open (today\'s gap is not tomorrow\'s)', () => {
    expect(nowRows(view(phase('CLOSED', HHMM(18, 0)), {gift: null})).rows.map(r => r.key)).toEqual(['events']);
  });
  it('a trend read for another index names it; no read at all leaves the row out', () => {
    const other = nowRows(view(phase('SESSION', HHMM(12, 0)), {trend: {value: 'Trend up', read: 'NIFTY 50, live reading', facts: [], pullback: '', other: 'SENSEX'}}));
    expect(other.rows.find(r => r.key === 'trend').sentence).toContain('not SENSEX');
    expect(nowRows(view(phase('SESSION', HHMM(12, 0)), {trend: {value: null}})).rows.map(r => r.key)).toEqual(['day', 'events']);
  });
  it('no row is made of a missing figure: no quote, no day row', () => {
    expect(nowRows(view(phase('SESSION', HHMM(12, 0)), {nifty: null})).rows.map(r => r.key)).toEqual(['trend', 'events']);
  });
  it('plain words on every line: no internal code, no ticket number, no raw key', () => {
    for (const ph of [phase('PREOPEN', HHMM(9, 5)), phase('SESSION', HHMM(9, 20)), phase('SESSION', HHMM(12, 0)), phase('AUCTION', HHMM(15, 20)), phase('CLOSED', HHMM(18, 0))]) {
      const out = nowRows(view(ph));
      for (const text of [out.title, ...out.rows.flatMap(r => [r.question, r.short, r.sentence])]) expect(screenGuardHits(text), text).toEqual([]);
    }
  });
});

describe('T-3759 the card', () => {
  it('draws one glance row per question with its short answer, titled by the stage', () => {
    const card = nowCard(view(phase('SESSION', HHMM(12, 0))));
    expect(card).toMatchObject({id: 'now', title: 'Now · Midday', urgency: 'info'});
    const html = renderWithQuery(card.body);
    expect(html).toContain('How is the day going?');
    expect(html).toContain('Which way is it leaning?');
    expect(html).toContain('Trend up');
  });
});
