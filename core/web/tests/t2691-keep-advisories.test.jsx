// T-2691 (2 Nov 2026: best +39,918 at 12:16, closed +11,839 after 10 more trades): Trades › Today shows the trades
// service's advisory lines (day.keep_advisories: given back past the give-back line of today's best; a re-entry within
// the cool-down minutes of a losing exit) as visible words, and nothing when there is none. Words only: no buy or sell
// words, nothing blocked (D-006). Mocked trades-service body (SIMULATED), no clock needed. Fails on the old code: no
// keepAdvisoryLines and no KeepAdvisories component.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {keepAdvisoryLines} from '../lib/keep-gains.js';
import KeepAdvisories from '../components/personal/KeepAdvisories.jsx';

const GIVE = 'Advisory: today\'s P&L has given back 70% of its best (best Rs 39,918 at 12:16, now Rs 11,839, 10 trades since; your give-back line is 50%). A fact about your own trades, not advice; nothing is blocked.';
const REENTRY = 'Advisory: you re-entered NIFTY 4 min after a losing exit (exit 12:31, re-entry 12:35; your cool-down preference is 30 min). A fact about your own trades, not advice; nothing is blocked.';
const DAY = {keep_advisories: [{kind: 'give_back', text: GIVE}, {kind: 'reentry_after_loss', text: REENTRY}]};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();

describe('T-2691: give-back and re-entry advisory lines on Trades', () => {
  it('shows each served line in the server words, give-back first', () => {
    expect(keepAdvisoryLines(DAY).map(l => l.text)).toEqual([GIVE, REENTRY]);
    const html = renderToStaticMarkup(<KeepAdvisories day={DAY} />);
    expect(html).toContain('data-testid="keep-advisories"');
    expect(text(html)).toBe(`${GIVE} ${REENTRY}`);
    expect(text(html)).not.toMatch(/\b(buy|sell|should|stop trading)\b/i);
  });
  it('draws nothing when the service sent no line (or an unreadable list)', () => {
    expect(renderToStaticMarkup(<KeepAdvisories day={{keep_advisories: []}} />)).toBe('');
    expect(renderToStaticMarkup(<KeepAdvisories day={null} />)).toBe('');
    expect(keepAdvisoryLines({keep_advisories: [{kind: 'x'}, null, 'text']})).toEqual([]);
  });
});
