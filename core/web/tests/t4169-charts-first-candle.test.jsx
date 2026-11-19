// T-4169 (live 19 Nov 2026, 08:33-09:19, Charts NIFTY 15m): 'From the open' was measured from YESTERDAY's open until the first
// candle of today closed (09:30), and the head said 'last candle 15:30 · 17 h 49 min ago'. While the market is open and no
// candle of today has closed, the change from the open is not drawn ('waiting for today's first candle') and the corner names
// the earlier candle by its day. SIMULATED candles, fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {candleSession} from '../lib/market-day';
import {lastCandleText} from '../components/chart/model';
import {changeFromOpen, chartKpis} from '../components/chart/chart-kpis';
import {HighLowCard} from '../components/chart/ChartCards';

const sec = (day, hms = '00:00:00') => Math.floor(Date.parse(`${day}T${hms}+05:30`) / 1000);
const bar = (time, close = 100) => ({time, open: close - 0.5, high: close + 1, low: close - 1, close, volume: 0});
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const yesterday = [bar(sec('2026-11-18', '09:15:00'), 25300), bar(sec('2026-11-18', '15:15:00'), 25227.95)];
const today = [bar(sec('2026-11-19', '09:15:00'), 25190), bar(sec('2026-11-19', '09:30:00'), 25200)];

describe('T-4169 no change from the open before today has a closed candle', () => {
  it('an earlier session gives no change while today is given, today and the old call keep theirs', () => {
    const s = candleSession(yesterday);
    expect(changeFromOpen(s, 25190, '2026-11-19')).toBeNull();
    expect(changeFromOpen(s, 25190)?.change).toBeCloseTo(25190 - s.open);   // no date given: the rule as before
    expect(changeFromOpen(candleSession(today), 25210, '2026-11-19')?.change).toBeCloseTo(25210 - 25189.5);
  });

  const index = (closed, tone = 'LIVE') => chartKpis({d: {closed, lastPrice: 25190, age: {tone}, lines: [], indexSeries: true, intraday: true,
    phase: {date: '2026-11-19'}}, view: {}}).find(k => k.id === 'change');

  it('the index tile says it waits for today\'s first candle, then shows today\'s change', () => {
    const waiting = index(yesterday);
    expect(waiting.value).toBeNull();
    expect(waiting.reason).toBe('waiting for today\'s first candle');
    expect(index(today).value).toMatch(/^\+0\.\d\d %$/);
  });

  it('a closed market keeps its last-session wording', () => {
    const tile = index(yesterday, 'CLOSED');
    expect(tile.label).toBe('Last session, from the open');
    expect(tile.value).not.toBeNull();
  });

  it('the High-low card draws no change from yesterday\'s open while the market is open', () => {
    const html = text(renderToStaticMarkup(<HighLowCard facts={candleSession(yesterday)} price={25190} timeframe="15minute" today="2026-11-19" />));
    expect(html).toMatch(/From open —/);
    const closed = text(renderToStaticMarkup(<HighLowCard facts={candleSession(yesterday)} price={25190} timeframe="15minute" today="2026-11-19" closed />));
    expect(closed).not.toMatch(/From open —/);
  });
});

describe('T-4169 the corner names a candle of an earlier session by its day', () => {
  const now = sec('2026-11-19', '09:20:00');
  it('earlier day: its day and time, not hours ago; today\'s candle keeps its age', () => {
    expect(lastCandleText(sec('2026-11-18', '15:15:00'), '15minute', now, {today: '2026-11-19', waiting: true}))
      .toBe('last candle Wed 18 Nov 15:30 · today’s first candle is not in yet');
    expect(lastCandleText(sec('2026-11-18', '15:15:00'), '15minute', now, {today: '2026-11-19'})).toBe('last candle Wed 18 Nov 15:30');
    expect(lastCandleText(sec('2026-11-19', '09:00:00'), '15minute', now, {today: '2026-11-19', waiting: true})).toBe('last candle 09:15 · 5 min ago');
  });
});
