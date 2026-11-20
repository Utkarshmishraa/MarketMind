// T-4281 (live review 20 Nov 2026): an option chart said 'last closed 15:45' and the Bank NIFTY hourly chart 'last closed 16:15'.
// A candle never ends after its series' close that day: an index or stock series closes at the cash close (15:30), a derivative at
// the F&O continuous end of the served schedule era (15:40 in the era of 19 Nov: so its 15:30 candle is real trading, ending 15:40,
// never 15:45), and no candle starts at or after that close. The times come from the schedule (the session owner), never coded.
// SIMULATED candles, fixed clock; fails on the old code (every label added the full interval).
import {describe, expect, it} from 'vitest';
import {candleEnd, closedCandles, inSessionCandles, lastCandleText, legendLine} from '../components/chart/model';
import {configContext} from './support/config-context.js';

const sec = (day, hms = '00:00:00') => Math.floor(Date.parse(`${day}T${hms}+05:30`) / 1000);
const bar = (time) => ({time, open: 100, high: 101, low: 99, close: 100, volume: 10});
const DAY = '2026-11-19';
const {schedule} = configContext();
const NOW = sec('2026-11-20', '04:30:00');
const quarters = (until) => { const out = []; for (let t = sec(DAY, '09:15:00'); t <= sec(DAY, until); t += 900) out.push(bar(t)); return out; };

describe('T-4281 a candle ends at its series close', () => {
  it('an index series: the 15:30 candle is no trading, and the last candle ends 15:30', () => {
    const raw = quarters('15:30:00');   // the last one starts AT the cash close
    const closed = closedCandles(raw, '15minute', NOW, {schedule, freezeKind: 'index'}).closed;
    expect(raw.length).toBe(26);
    expect(closed.length).toBe(25);
    expect(legendLine({closed, timeframe: '15minute', schedule, freezeKind: 'index'})).toMatch(/^last closed 15:30 · 25 candles · 09:15.15:30 IST/);
    expect(inSessionCandles(raw, '15minute', null, 'index').length).toBe(26);   // no schedule read: nothing is guessed away
  });

  it('an option series: its 15:30 candle is real trading to 15:40; the label says 15:40, never 15:45', () => {
    const raw = [...quarters('15:30:00'), bar(sec(DAY, '15:45:00'))];   // a candle at 15:45 starts after the F&O close
    const closed = closedCandles(raw, '15minute', NOW, {schedule, freezeKind: null}).closed;
    expect(closed.length).toBe(26);
    expect(candleEnd(sec(DAY, '15:30:00'), '15minute', schedule, null)).toBe(sec(DAY, '15:40:00'));
    expect(legendLine({closed, timeframe: '15minute', schedule, freezeKind: null})).toMatch(/^last closed 15:40 · 26 candles · 09:15.15:40 IST/);
    expect(lastCandleText(closed.at(-1).time, '15minute', NOW, {today: '2026-11-20', schedule, freezeKind: null})).toMatch(/^last candle Thu 19 Nov 15:40/);
  });

  it('an hourly index candle from 15:15 ends at 15:30, not 16:15', () => {
    const hourly = [0, 1, 2, 3, 4, 5].map((i) => bar(sec(DAY, '09:15:00') + i * 3600));
    hourly.push(bar(sec(DAY, '15:15:00')));
    const closed = closedCandles(hourly, '60minute', NOW, {schedule, freezeKind: 'index'}).closed;
    expect(closed.length).toBe(7);
    expect(candleEnd(sec(DAY, '15:15:00'), '60minute', schedule, 'index')).toBe(sec(DAY, '15:30:00'));
    expect(candleEnd(sec(DAY, '10:15:00'), '60minute', schedule, 'index')).toBe(sec(DAY, '11:15:00'));
    expect(legendLine({closed, timeframe: '60minute', schedule, freezeKind: 'index'})).toMatch(/^last closed 15:30 · 7 candles · 09:15.15:30 IST/);
  });

  it('at 15:40 the last hourly index candle is closed, not "forming" until 16:15', () => {
    const hourly = [bar(sec(DAY, '14:15:00')), bar(sec(DAY, '15:15:00'))];
    const split = closedCandles(hourly, '60minute', sec(DAY, '15:40:00'), {schedule, freezeKind: 'index'});
    expect(split.forming).toBeNull();
    expect(split.closed.length).toBe(2);
  });
});
