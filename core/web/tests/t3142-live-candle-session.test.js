// T-3142: the forming candle's bucket is anchored on the session's real open from the shell's session answer, never a 09:15
// literal. Fails on the old code: a Muhurat 15-minute tick landed in a 14:15 bucket, before the 14:20 open, and an unknown
// day still got a bucket. Session answers are SIMULATED in the GET /api/ideas/session/mode shape; the Muhurat times are the
// served row NSE-MUHURAT-2026 (NSE/FAOP/76940, NSE/CMTR/76941), read below so a schedule change moves this test. The server
// side of the answer: core/ideas/tests/test_t3142_session_answer_open.py.
import { afterEach, describe, expect, it } from 'vitest';
import { liveBucketTime, liveCandleNote, nextLiveCandle, sessionOpenEpoch } from '../components/chart/live-candle.js';
import { publishShellSession } from '../lib/shell-session';
import { configContext } from './support/config-context.js';

const at =(day, hms) => Math.floor(Date.parse(`${day}T${hms}+05:30`) / 1000);
const answer = (date, open, more = {}) => ({ mode: 'LIVE', schedule: { date, state: 'OPEN', verified: true,
  segments: { CM_CAS: { continuous: [open, '15:15'] } }, ...more } });
const MUHURAT = '2026-11-08', NORMAL = '2026-11-06';
const muhuratOpen = () => configContext().schedule.session_days.special[MUHURAT].segments.CM_CAS.continuous[0];

afterEach(() => publishShellSession(null));

describe('T-3142 the live candle bucket follows the session open', () => {
  it('Muhurat: buckets start at the schedule open, 14:20 from the NSE circular row', () => {
    expect(muhuratOpen()).toBe('14:20');
    const s = answer(MUHURAT, muhuratOpen());
    expect(sessionOpenEpoch(at(MUHURAT, '14:31:10'), s)).toBe(at(MUHURAT, '14:20:00'));
    expect(liveBucketTime(at(MUHURAT, '14:21:00'), 900, s)).toBe(at(MUHURAT, '14:20:00'));   // old code: 14:15
    expect(liveBucketTime(at(MUHURAT, '14:36:00'), 900, s)).toBe(at(MUHURAT, '14:35:00'));   // old code: 14:30
    expect(liveBucketTime(at(MUHURAT, '15:25:00'), 3600, s)).toBe(at(MUHURAT, '15:20:00'));  // old code: 15:15
    expect(liveBucketTime(at(MUHURAT, '14:22:59'), 60, s)).toBe(at(MUHURAT, '14:22:00'));
    expect(nextLiveCandle(null, { at: at(MUHURAT, '14:21:00'), ltp: 100 }, 900, [], s).time).toBe(at(MUHURAT, '14:20:00'));
  });

  it('normal day: 09:15 comes from the answer and the grid is unchanged', () => {
    const s = answer(NORMAL, '09:15');
    expect(liveBucketTime(at(NORMAL, '09:16:30'), 300, s)).toBe(at(NORMAL, '09:15:00'));
    expect(liveBucketTime(at(NORMAL, '10:20:00'), 3600, s)).toBe(at(NORMAL, '10:15:00'));
    expect(liveBucketTime(at(NORMAL, '09:44:59'), 900, s)).toBe(at(NORMAL, '09:30:00'));
  });

  it.each([
    ['not read yet', null],
    ['an old answer without a schedule', { mode: 'LIVE' }],
    ['an unverified day', answer(NORMAL, '09:15', { state: 'UNVERIFIED', verified: false })],
    ['a holiday', answer(NORMAL, '09:15', { state: 'HOLIDAY' })],
    ['no continuous window', { schedule: { date: NORMAL, state: 'OPEN', verified: true, segments: {} } }],
    ['an answer for another day', answer('2026-11-05', '09:15')],
  ])('unknown day (%s): no bucket, no forming candle, and the chart says so', (_why, session) => {
    const tick = { at: at(NORMAL, '10:00:00'), ltp: 100 };
    expect(liveBucketTime(tick.at, 300, session)).toBeNull();
    const previous = { time: at(NORMAL, '09:55:00'), open: 99, high: 99, low: 99, close: 99 };
    expect(nextLiveCandle(previous, tick, 300, [], session)).toBeNull();   // the old bar is not kept growing either
    expect(liveCandleNote(tick, 300, session)).toMatch(/No forming candle/);
  });

  it('no note while the bucket is known, without a tick, or on day and week charts', () => {
    const s = answer(NORMAL, '09:15');
    expect(liveCandleNote({ at: at(NORMAL, '10:00:00'), ltp: 1 }, 300, s)).toBe('');
    expect(liveCandleNote(null, 300, null)).toBe('');
    expect(liveCandleNote({ at: at(NORMAL, '10:00:00'), ltp: 1 }, null, null)).toBe('');
  });

  it("reads the shell's published answer by default (the stream callbacks hold no session of their own)", () => {
    const tick = { at: at(MUHURAT, '14:21:00'), ltp: 100 };
    expect(nextLiveCandle(null, tick, 900, [])).toBeNull();
    publishShellSession(answer(MUHURAT, '14:20'));
    expect(nextLiveCandle(null, tick, 900, []).time).toBe(at(MUHURAT, '14:20:00'));
  });
});
