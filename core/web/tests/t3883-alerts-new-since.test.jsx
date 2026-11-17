// T-3883 (live 17 Nov 2026 11:17 IST: the alert control said "18 new since 12:34", yesterday's last look printed as a
// time of today): the "new since" time names its day when the last look was on an earlier IST day, is the 24-hour IST
// time of the one clock helper (lib/ist-format.js) otherwise, and a look ahead of the clock counts nothing. Fails on the
// old code: "since 12:34" with no day. Fixed clock; no browser.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {newSince} from '../lib/alert-view.js';
import {alertsChipView} from '../components/alerts-global/alert-count.js';
import {AlertsButton} from '../components/shell/Strip.jsx';

const NOW = Date.parse('2026-11-17T05:47:00Z');          // Tue 17 Nov 2026, 11:17 IST
const yesterday = Date.parse('2026-11-16T07:04:00Z');    // Mon 16 Nov, 12:34 IST
const today = Date.parse('2026-11-17T04:30:00Z');        // 10:00 IST
const times = [NOW - 60_000, NOW - 120_000];

describe('T-3883: "new since" says the right time of the last look', () => {
  it('a look on an earlier day names its day; today a 24-hour IST time; a look ahead of the clock counts nothing', () => {
    expect(newSince(times, yesterday, NOW).text).toBe('2 new since Mon 12:34');   // old: '2 new since 12:34' at 11:17
    expect(newSince(times, today, NOW).text).toBe('2 new since 10:00');
    expect(newSince(times, NOW + 3_600_000, NOW).text).toBe('');
    expect(alertsChipView({open: 2, state: 'ok', times}, yesterday, NOW).fresh).toBe('2 new since Mon 12:34');
  });
  it('the header control says it with the header clock', () => {
    const btn = renderToStaticMarkup(<AlertsButton alerts={{open: 2, critical: 0, state: 'ok', times, actNow: {count: 2, ideas: 2, trades: 0, critical: 0}}}
      seenAt={yesterday} now={NOW} />);
    expect(btn).toContain('2 new since Mon 12:34');
  });
});
