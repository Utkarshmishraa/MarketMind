// T-4169 (live 19 Nov 2026, 08:33-09:19, Charts NIFTY 15m): 'From the open' was measured from YESTERDAY's open until the first
// candle of today closed (09:30), and the head said 'last candle 15:30 · 17 h 49 min ago'. While the market is open and no
// candle of today has closed, the change from the open is not drawn ('waiting for today's first candle') and the corner names
// the earlier candle by its day. SIMULATED candles, fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {candleSession} from '../lib/market-day';
import {lastCandleText} from '../components/chart/model';
import {whyTexts} from '../lib/chart-teaching';
import {levelName, paintPriceLines} from '../components/chart/display';
import {QueryClient} from '@tanstack/react-query';
import {MOOD_READ_RETRIES} from '../hooks/useMood';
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

  it('a 1D chart never sets an earlier day\'s move beside the live price: today\'s open or no figure', () => {
    const day = (forming) => chartKpis({d: {closed: [bar(sec('2026-11-18'), 25227.95)], forming, lastPrice: 25190, age: {tone: 'LIVE'},
      lines: [], indexSeries: true, intraday: false, phase: {date: '2026-11-19'}}, view: {}}).find(k => k.id === 'change');
    expect(day(null).value).toBeNull();
    expect(day(bar(sec('2026-11-19'), 25150)).value).toBe(`+${((25190 - 25149.5) / 25149.5 * 100).toFixed(2)} %`);
  });

  it('a closed market keeps its last-session wording', () => {
    const tile = index(yesterday, 'CLOSED');
    expect(tile.label).toBe('From the open');   // T-4280: the session's day is the unit
    expect(tile.unit).toMatch(/^\w{3} \d{1,2} \w{3}$/);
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

describe('T-3993 the closing-auction help says what a stock and the index do, from the schedule times', () => {
  it('a stock has no candle from the auction start; the index keeps a flat candle', () => {
    const text = whyTexts({freezeStart: '15:15', freezeEnd: '15:35', auctionStart: '15:15', auctionEnd: '15:35', foClose: '15:40'}).frozen;
    expect(text).toContain('Stocks trade only in the closing auction 15:15–15:35: no stock candle then');
    expect(text).toContain('The index stays flat until its close prints');   // T-3993: the live data: flat to 15:27, the close printed at 15:28
    expect(text.length).toBeLessThan(170);
    expect(text).toContain('Options trade to 15:40');
    expect(text).not.toContain('so the index freezes too');
  });
  it('the auction times follow their own schedule row', () => {
    const text = whyTexts({freezeStart: '15:30', freezeEnd: '15:45', auctionStart: '15:30', auctionEnd: '15:45', foClose: '15:45'}).frozen;
    expect(text).toContain('closing auction 15:30–15:45');
  });
});

describe('T-3991 past three titled lines each draws a short tag, not a wide box', () => {
  const line = (id, group, title, price) => ({id, group, title, price, color: '#888', lineWidth: 1, lineStyle: 0});
  const paint = lines => {
    const made = [];
    paintPriceLines({createPriceLine: o => { made.push(o); return o; }, removePriceLine() {}}, [], lines, {ideas: true, mine: true, labels: true}, 25200);
    return made.map(o => o.title);
  };
  it('three titled lines keep their full words; five shorten every title to the words before the first dot', () => {
    const three = [line('a', 'idea', 'Idea stop 25,337.6 · 25350 CE', 25337.6), line('b', 'oi', 'PUT OI 25,300 · +3,68,10,995 today · weak', 25300), line('c', 'oi', 'MAX PAIN 25,400', 25400)];
    expect(paint(three)).toEqual(['Idea stop 25,337.6 · 25350 CE', 'PUT OI 25,300 · +3,68,10,995 today · weak', 'MAX PAIN 25,400']);
    const five = [...three, line('d', 'idea', 'Idea stop 25,288.19 · 25400 CE', 25288.19), line('e', 'oi', 'CALL OI 25,500 · +1,00,000 today', 25500)];
    expect(paint(five)).toEqual(['Idea stop', 'PUT OI', 'MAX PAIN', 'Idea stop', 'CALL OI']);
  });
});

describe('T-4001 the 20-day and 52-week levels say they stop before today', () => {
  it('the Levels list names them "before today" (they leave out the session on screen)', () => {
    expect(levelName('20D H 25,424.35').name).toBe('20-day high before today');
    expect(levelName('52W L 22,179.9').name).toBe('52-week low before today');
    expect(levelName('PDH 25,390.8').name).toBe('Yesterday high');
  });
});

describe('T-4004 a cold first read of the market mood is read again before the card says not available', () => {
  it('one more read is allowed, and a first read that fails then recovers ends with the mood', async () => {
    expect(MOOD_READ_RETRIES).toBeGreaterThanOrEqual(1);
    let calls = 0;
    const client = new QueryClient();
    const mood = await client.fetchQuery({queryKey: ['mood'], retry: MOOD_READ_RETRIES, retryDelay: 1,
      queryFn: async () => { calls += 1; if (calls === 1) throw new Error('timed out'); return {items: [{symbol: 'NIFTY'}]}; }});
    expect(calls).toBe(2);
    expect(mood.items[0].symbol).toBe('NIFTY');
  });
});
