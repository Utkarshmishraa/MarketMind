// T-4147 (19 Nov 2026 triage: the market mood polled every 60 s all night). The mood reads follow the one poll cadence
// (lib/poll-cadence): their own 60 s in session or while the session is unknown, the slow off-market period when the
// decisions service says CLOSED or HOLIDAY. Fails on the old code: a fixed 60 s refetchInterval. SIMULATED session answers.
import {afterEach, describe, expect, it} from 'vitest';
import {MOOD_OPTIONS, moodPollMs} from '../hooks/useMood';
import {OFF_MARKET_POLL_MS} from '../lib/poll-cadence';
import {publishShellSession} from '../lib/shell-session';

afterEach(() => publishShellSession(null));

describe('mood poll period', () => {
  it('is 60 s in session and when the session is not known, slow off-market', () => {
    expect(moodPollMs()).toBe(60_000);                                   // not read yet: fresh, never a guessed closed market
    publishShellSession({mode: 'LIVE', trading_day: true});
    expect(moodPollMs()).toBe(60_000);
    publishShellSession({mode: 'PRE_OPEN', trading_day: true});
    expect(moodPollMs()).toBe(60_000);
    publishShellSession({mode: 'CLOSED', trading_day: true});
    expect(moodPollMs()).toBe(OFF_MARKET_POLL_MS);
    publishShellSession({mode: 'HOLIDAY', trading_day: false});
    expect(moodPollMs()).toBe(OFF_MARKET_POLL_MS);
  });

  it('is what every mood query hands the scheduler, read again at each poll (a function, not a fixed number)', () => {
    expect(MOOD_OPTIONS.refetchInterval).toBe(moodPollMs);
    expect(MOOD_OPTIONS.refetchIntervalInBackground).toBe(false);
  });
});
