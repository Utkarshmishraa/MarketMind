// T-4026 (owner 17 Nov 2026 14:10: "Next session's list (built in session) / No list yet today. Built shortly before the
// close for the next session." for most of the session). Old behaviour: one vague sentence. Now, while there is no
// in-session list, the card is one slim line: the build time the ideas service serves (provisional_build, from the jobs
// loop's own trigger) and the list in force now; when the list exists it is the normal card. SIMULATED answers.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {watchlistCards} from '../components/dashboard/pickCards';

const BLOCK = {state: 'PAST', label: 'RESEARCH', heading: "For Tue 17 Nov, from Mon 16 Nov's close: 12 picks",
  target_session: '2026-11-17', picks: [], provisional_build: {at: '15:10', state: 'DUE', text: 'Built at 15:10 today'}};
const card = block => watchlistCards({desk: {count: 0}, plan: {tomorrow_watchlist: block}, readFailures: {}})
  .find(c => c.id === 'provisional');
const text = html => html.replace(/<[^>]+>/g, '').replace(/&#x27;/g, '\'');

describe('the next session list while it is not built yet', () => {
  it('is one slim line with the served build time and the list in force', () => {
    const c = card(BLOCK);
    const line = text(render(c.body));
    expect(line).toBe("Built at 15:10 today · In force: For Tue 17 Nov, from Mon 16 Nov's close: 12 picks");
    expect(line).not.toContain('No list yet today');
    expect(line.length).toBeLessThan(100);
    expect(c.w).toBe(1);
  });
  it('says it is not built today on a day without a session', () => {
    const c = card({...BLOCK, provisional_build: {at: null, state: 'NOT_TODAY', text: 'Not built today: no session'}});
    expect(text(render(c.body))).toMatch(/^Not built today: no session · In force: For Tue 17 Nov/);
  });
  // REOPENED 19 Nov 2026 (live, in session 09:20: no "Next session's list" card or line anywhere): the list in force for
  // today still carried "Since the 15:10 list: ..." (yesterday's in-session list against it), which the page read as
  // "today's in-session list has been replaced" and dropped the line. Fails on the old code: no provisional card.
  const CHANGED = {...BLOCK, target_session: '2026-11-19', heading: "For Thu 19 Nov, from Wed 18 Nov's close: 16 picks",
    changes: {text: 'Since the 15:10 list: added NAM-INDIA, INOXWIND. dropped DIXON.'}};
  const cardsOn = (day, block = CHANGED) => watchlistCards({desk: {count: 0}, plan: {tomorrow_watchlist: block}, readFailures: {}, phase: {date: day}});
  it('in the list\'s own session the line is drawn with the served build time, beside the list and its change line', () => {
    const cards = cardsOn('2026-11-19');
    const line = text(render(cards.find(c => c.id === 'provisional').body));
    expect(line).toBe("Built at 15:10 today · In force: For Thu 19 Nov, from Wed 18 Nov's close: 16 picks");
    expect(render(cards.find(c => c.id === 'watchlist').body)).toContain('Since the 15:10 list: added NAM-INDIA');
  });
  it('the build time is the served one, never a time of the page\'s own', () => {
    const late = cardsOn('2026-11-19', {...CHANGED, provisional_build: {at: '15:10', state: 'LATE', text: 'Due at 15:10 today, not built yet'}});
    expect(text(render(late.find(c => c.id === 'provisional').body))).toMatch(/^Due at 15:10 today, not built yet · In force: /);
    const none = cardsOn('2026-11-19', {...CHANGED, provisional_build: undefined});
    expect(text(render(none.find(c => c.id === 'provisional').body))).toMatch(/^Built before the close · In force: /);
  });
  it('once the evening list is for a later session it has replaced the in-session one: no second line', () => {
    const cards = cardsOn('2026-11-18');
    expect(cards.find(c => c.id === 'provisional')).toBeUndefined();
    expect(render(cards.find(c => c.id === 'watchlist').body)).toContain('Since the 15:10 list');
  });
  it('is the normal card once the list exists', () => {
    const c = card({...BLOCK, provisional: true, provisional_build: null, heading: 'Provisional · for tomorrow · built 15:10: 0 picks'});
    expect(c.title).toBe('Provisional · for tomorrow · built 15:10: 0 picks');
    expect(render(c.body)).not.toContain('provisional-build');
  });
});
