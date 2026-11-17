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
  it('is the normal card once the list exists', () => {
    const c = card({...BLOCK, provisional: true, provisional_build: null, heading: 'Provisional · for tomorrow · built 15:10: 0 picks'});
    expect(c.title).toBe('Provisional · for tomorrow · built 15:10: 0 picks');
    expect(render(c.body)).not.toContain('provisional-build');
  });
});
