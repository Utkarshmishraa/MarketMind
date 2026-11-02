import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {IndexDayLine, SPARK_WAIT_MS, sparkCloses, sparkReadPlan} from '../components/dashboard/IndexSpark';

// T-2667 (live 2 Nov): in session the Dashboard's NIFTY card ended its day line at the previous close (23,053.1, the
// last session's bars the broker's 1D read answers before today's first bar) while NIFTY traded at 23,296.
const bar = (date, close) => ({date, close});
const friday = [bar('2026-10-30T15:20:00+05:30', 23060), bar('2026-10-30T15:25:00+05:30', 23053.1)];
const today = [bar('2026-11-02T09:15:00+05:30', 23266.95), bar('2026-11-02T11:45:00+05:30', 23298.35)];
const DAY = '2026-11-02';

describe('index day line in session (T-2667)', () => {
  it('in session draws only today\'s bars, never the last session ending at the previous close', () => {
    expect(sparkCloses(friday, {live: true, day: DAY})).toEqual([]);
    expect(sparkCloses([...friday, ...today], {live: true, day: DAY})).toEqual([23266.95, 23298.35]);
    const html = render(<IndexDayLine symbol="NIFTY" closes={sparkCloses(friday, {live: true, day: DAY})} previous={23053.1} className="x" />);
    expect(html).not.toContain('23,053.1');
  });

  it('closed or pre-open keeps the last session\'s line (its last close)', () => {
    expect(sparkCloses(friday, {live: false, day: DAY})).toEqual([23060, 23053.1]);
  });

  it('the end label is the latest bar of today', () => {
    const html = render(<IndexDayLine symbol="NIFTY" closes={sparkCloses(today, {live: true, day: DAY})} previous={23053.1} className="x" />);
    expect(html).toContain('23,298.4');
  });

  it('the read is keyed by the live day and re-read every minute while today\'s line is missing', () => {
    const list = ['NIFTY', 'BANKNIFTY'];
    expect(sparkReadPlan(list, false, DAY, undefined)).toEqual({key: ['index-sparks', list, 'closed'], intervalMs: 0});
    const waiting = sparkReadPlan(list, true, DAY, {NIFTY: [], BANKNIFTY: [1, 2]});
    expect(waiting).toEqual({key: ['index-sparks', list, DAY], intervalMs: SPARK_WAIT_MS});
    expect(sparkReadPlan(list, true, DAY, {NIFTY: [1, 2], BANKNIFTY: [1, 2]}).intervalMs).toBe(5 * 60_000);
  });
});
