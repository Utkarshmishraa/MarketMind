// Charts hotfix 19 Nov 2026 (the click audit of 17 Nov, in session): Range 1D drew five sessions (T-3886, T-3988); a
// Range or Candle choice changed the other select with no word (T-3987); day and week candles read 'last candle 00:00 ·
// 16 Nov ago', 'last closed week of Mon 16 Nov' on Tue 17 Nov and spans without a year (T-3990); the tile and the
// High-low card gave two 'From the open' numbers (T-3997); the index buttons left the address on NIFTY and Charts had no
// Option chain link (T-3998); the right column did not scroll on its own (T-4053). Every one fails on the old code.
// SIMULATED candles, fixed clock.
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {chooseRange, chooseTimeframe} from '../lib/chart-history';
import {candleSession} from '../lib/market-day';
import {deriveChart} from '../components/chart/derive';
import {closedCandles, lastCandleText, legendLine, resolveView, shownFrom} from '../components/chart/model';
import {chainLink, chartLinkSearch, parseChartLink} from '../components/chart/display';
import {changeFromOpen, chartKpis} from '../components/chart/chart-kpis';
import {HighLowCard} from '../components/chart/ChartCards';
import {Toolbar} from '../components/chart/ChartToolbar';
import {configContext} from './support/config-context.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const sec = (day, hms = '00:00:00') => Math.floor(Date.parse(`${day}T${hms}+05:30`) / 1000);
const bar = (time, close = 100) => ({time, open: close - 0.5, high: close + 1, low: close - 1, close, volume: 10});
/** 15-minute bars of one session from 09:15 up to (not including) `until`. */
const session15 = (day, until = '15:30:00') => {
  const out = [];
  for (let t = sec(day, '09:15:00'); t < sec(day, until); t += 900) out.push(bar(t));
  return out;
};

describe('T-3886 / T-3988 Range 1D shows the newest session; the sessions before it are context', () => {
  const days = ['2026-11-11', '2026-11-12', '2026-11-13', '2026-11-16'];
  const candles = [...days.flatMap(d => session15(d)), ...session15('2026-11-17', '11:15:00')];
  const {schedule, calendar, staleSeconds} = configContext();
  const derive = range => deriveChart({payload: {candles, levels: {}, is_index: true, range_start: sec('2026-11-16')}, timeframe: '15minute',
    nowSec: sec('2026-11-17', '11:16:00'), config: {schedule, calendar, staleSeconds, rules: {}}, view: resolveView({kind: 'index', symbol: 'NIFTY'}), groupsOn: {}, range});

  it('the first shown bar is today 09:15, and the footer counts the same candles as the High-low card', () => {
    expect(shownFrom('1D', candles, sec('2026-11-16'))).toBe(sec('2026-11-17', '09:15:00'));
    const d = derive('1D');
    expect(d.shownFrom).toBe(sec('2026-11-17', '09:15:00'));
    expect(d.legend).toMatch(/· 8 candles · 09:15–11:15 IST · \d+ earlier candles loaded to the left for context$/);
    expect(candleSession(d.closed).candles).toBe(8);
  });
  it('other ranges start at the server range_start', () => {
    expect(shownFrom('5D', candles, sec('2026-11-11'))).toBe(sec('2026-11-11'));
    expect(shownFrom('5D', candles, null)).toBeNull();
  });
});

describe('T-3987 a Range or Candle choice keeps the other select, or says what it changed', () => {
  it('1-minute candles stay on Range 1M', () => {
    expect(chooseRange('1M', 'minute')).toEqual({range: '1M', timeframe: 'minute', note: ''});
  });
  it('Day candles on Range 1D: the candle changes and the note says so beside the selects', () => {
    const next = chooseRange('1D', 'day');
    expect(next.timeframe).toBe('15minute');
    expect(next.note).toBe('Candle 1D is not offered with Range 1D, so the candle is now 15m.');
    expect(chooseTimeframe('week', '1D')).toMatchObject({timeframe: 'week', range: '3M', note: 'Range 1D is not offered with Candle 1W, so the range is now 3M.'});
    expect(chooseTimeframe('5minute', '1D').note).toBe('');
    const d = {age: {tone: 'LIVE', text: ''}, lastPrice: 1, indexSeries: true};
    const html = renderToStaticMarkup(<Toolbar d={d} range="1D" timeframe="15minute" switchNote={next.note} onRange={() => {}} onTimeframe={() => {}} />);
    expect(text(html)).toContain('so the candle is now 15m.');
  });
});

describe('T-3990 day and week candles are named by their date, with a year on a long span', () => {
  const now = sec('2026-11-17', '11:48:00');
  it('the corner reads the day, never 00:00 or "16 Nov ago"', () => {
    expect(lastCandleText(sec('2026-11-16'), 'day', now)).toBe('last candle Mon 16 Nov');
    expect(lastCandleText(sec('2026-11-09'), 'week', now)).toBe('last candle week of Mon 9 Nov');
    expect(lastCandleText(sec('2026-11-17', '11:30:00'), '15minute', now)).toBe('last candle 11:45 · 3 min ago');
  });
  it('a span over 300 days names the year', () => {
    const closed = [bar(sec('2025-11-17')), bar(sec('2026-11-16'))];
    expect(legendLine({closed, timeframe: 'day'})).toBe('last closed Mon 16 Nov 2026 · 2 candles · Mon 17 Nov 2025 to Mon 16 Nov 2026');
  });
  it('on Tue 17 Nov the last closed week is the week of 9 Nov; this week is forming', () => {
    const daysBars = ['2026-11-09', '2026-11-10', '2026-11-11', '2026-11-12', '2026-11-13', '2026-11-16', '2026-11-17'].map(d => bar(sec(d)));
    const split = closedCandles(daysBars, 'week', now, {closeKnownMin: 935});
    expect(split.closed.at(-1).time).toBe(sec('2026-11-09'));
    expect(split.forming.time).toBe(sec('2026-11-16'));
    expect(legendLine({...split, timeframe: 'week', weekly: true})).toMatch(/^last closed week of Mon 9 Nov · this week’s candle forming, not drawn/);
    // after Tuesday's close the week still has sessions to trade (the schedule says so); on Saturday it is closed
    const {schedule} = configContext();
    expect(closedCandles(daysBars, 'week', sec('2026-11-17', '18:00:00'), {closeKnownMin: 935, schedule}).forming?.time).toBe(sec('2026-11-16'));
    expect(closedCandles(daysBars, 'week', sec('2026-11-21', '10:00:00'), {closeKnownMin: 935, schedule}).forming).toBeNull();
  });
});

describe('T-3997 one "From the open" number: the tile and the High-low card use the same price', () => {
  it('both read the price now against the session open', () => {
    const closed = [bar(sec('2026-11-17', '09:15:00'), 100), bar(sec('2026-11-17', '09:30:00'), 100.35)];
    closed[0].open = 100;
    const facts = candleSession(closed);
    expect(changeFromOpen(facts, 100.5).pct).toBeCloseTo(0.5);
    const tile = chartKpis({d: {closed, lastPrice: 100.5, age: {tone: 'LIVE'}, lines: []}, view: {}}).find(k => k.id === 'price');
    expect(tile.change).toBe('+0.5 % from the open');
    const card = text(renderToStaticMarkup(<HighLowCard facts={facts} price={100.5} timeframe="15minute" />));
    expect(card).toContain('(+0.50%)');
    expect(card).not.toContain('(+0.35%)');
  });
});

describe('T-4224 / T-4169 an index chart reads the header feed close and open', () => {
  const closed = [bar(sec('2026-11-17', '15:15:00'), 100)];
  const view = {chartSymbol: 'NIFTY 50'};
  it('market closed: the price is the exchange close of the shown day, not the last candle', () => {
    const indexFeed = {indices: [{symbol: 'NIFTY', last: 111, timestamp: '2026-11-18T09:20:00+05:30', last_session: {date: '2026-11-17', close: 101.5}}]};
    const tile = chartKpis({d: {closed, lastPrice: 100, indexSeries: true, age: {tone: 'CLOSED'}, lines: []}, view, indexFeed}).find(k => k.id === 'price');
    expect(tile.value).toBe('101.50');
  });
  it('before the first candle of today closes, the move is from the open in the feed', () => {
    const indexFeed = {indices: [{symbol: 'NIFTY', open: 200, last: 202, timestamp: '2026-11-18T09:20:00+05:30'}]};
    const tile = chartKpis({d: {closed, lastPrice: 202, indexSeries: true, intraday: true, phase: {date: '2026-11-18'}, age: {tone: 'LIVE'}, lines: []}, view, indexFeed}).find(k => k.id === 'change');
    expect(tile.value).toBe('+1.00 %');
  });
});

describe('T-3998 a chosen chart is in the address; an index links to its Option chain', () => {
  it('the address is the link parseChartLink reads back', () => {
    for (const sel of [{kind: 'index', symbol: 'BANKNIFTY'}, {kind: 'stock', symbol: 'NIFTY26N1725200CE', exchange: 'NFO'}, {kind: 'trade', id: 'leg-1'}]) {
      expect(parseChartLink(chartLinkSearch(sel))).toEqual(sel);
    }
    expect(chartLinkSearch({kind: 'index', symbol: 'SENSEX'})).toBe('?symbol=SENSEX');
  });
  it('an index chart links to its chain; a stock does not', () => {
    expect(chainLink(resolveView({kind: 'index', symbol: 'BANKNIFTY'}))?.href).toBe('/option-chain?index=BANKNIFTY');
    expect(chainLink(resolveView({kind: 'stock', symbol: 'RELIANCE'}))).toBeNull();
  });
});

describe('T-4053 the right column scrolls on its own beside the chart', () => {
  const css = readFileSync(path.resolve(here, '../components/chart/LiveChart.module.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const view = readFileSync(path.resolve(here, '../components/chart/ChartsView.jsx'), 'utf8');
  it('the context column is the shared side scroller, held to the chart grid height, and flows under the chart when narrow', () => {
    expect(view).toMatch(/<aside className=\{`\$\{styles\.context\} \$\{styles\.side\} ui-side-scroll`\}/);
    const fill = css.slice(css.indexOf('container-type: size'));
    expect(fill.slice(0, fill.indexOf('}\n}'))).toMatch(/\.grid > \.context \{ max-height: 100cqh; \}/);
    expect(css).toMatch(/\.grid > \.context \{ position: static; max-height: none; overflow: visible; \}/);
  });
});
