// Owner 6 Nov, Charts: "I don't see the current trend line", "zoom in and out", "there is text saying invalidation".
// Every candle and idea below is SIMULATED, except the NIFTY bars, which copy the shape of the 6 Nov 15-minute session.
import { describe, expect, it } from 'vitest';
import { LEVEL_GROUPS_DEFAULT, TREND_LINE_STYLE, ideaLevelsFor, trendBreakMarkers, trendLines } from '@/lib/chart-history';
import { defaultWindow, wireChartInteraction, zoomChart } from '@/lib/chart-interaction';
import { candlesToPaint, formingToDraw } from '@/components/chart/live-candle';
import { deriveChart } from '@/components/chart/derive';
import { resolveView } from '@/components/chart/model';
import { tradeLines } from '@/components/chart/trade-marks';
import { configContext } from './support/config-context.js';

const T0 = Math.floor(Date.parse('2026-11-06T09:15:00+05:30') / 1000), BAR = 900;
const at = i => T0 + i * BAR;
const bars = highs => highs.map((h, i) => ({ time: at(i), open: h - 0.5, high: h, low: h - 1, close: h - 0.5, volume: 0 }));
const line = (trend, id) => trend.lines.find(l => l.id === id);

// 6 Nov NIFTY: swing lows at 12:00 and 13:00; 14:15 was the forming candle at the owner's 14:26
const NIFTY = [[24539.2, 24388.05, 24502.85], [24582.05, 24500.5, 24573.35], [24673.55, 24563.05, 24626], [24656.3, 24603.4, 24642.25], [24698.25, 24634.75, 24698.25],
  [24702.6, 24617.1, 24618.75], [24646.45, 24582.85, 24589.45], [24634, 24563.35, 24613.95], [24623.5, 24587.1, 24614.85], [24629.7, 24590.2, 24608.9], [24626.35, 24581.8, 24619.8],
  [24662.2, 24570.75, 24662.2], [24700.3, 24648.6, 24683.85], [24701.5, 24672.45, 24697.6], [24702.05, 24662.05, 24679.1], [24726.55, 24647.05, 24716.45], [24754.15, 24713.25, 24726.6],
  [24780.4, 24725.4, 24780.4], [24825.45, 24776.45, 24823.05], [24839.9, 24774.65, 24805.65]].map(([high, low, close], i) => ({ time: at(i), open: close, high, low, close }));
const FORMING_1415 = at(20);

describe('the current trend line reaches the candle being watched', () => {
  it('the 6 Nov NIFTY rising support runs from its swings on to the forming candle, and says that part is a projection', () => {
    const trend = trendLines([], NIFTY, { currentTime: FORMING_1415 });
    const support = line(trend, 'trend_support');
    expect(support.anchors).toEqual([at(11), at(15)]);   // 12:00 and 13:00
    expect(support.broken).toBeNull();
    expect(support.points.at(-1).time).toBe(FORMING_1415);   // old code: stopped at the last closed candle, 14:00
    expect(support.points.at(-1).value).toBeCloseTo(24570.75 + (24647.05 - 24570.75) * (9 / 4), 1);
    expect(trend.notes.join(' ')).toContain('Rising support (swing lows): through the swings at 12:00 and 13:00, projected on to 14:15.');
    expect(trend.reason).toBe('');
  });

  it('without a forming candle the line ends at the latest closed candle', () => {
    expect(line(trendLines([], NIFTY), 'trend_support').points.at(-1).time).toBe(at(19));
  });

  // Falling swing highs at bars 2 and 6, then a rise with no newer swing high: the close of bar 11 (12:00) goes through the line
  const THROUGH = [8, 9, 12, 10, 9, 9, 11, 9, 8, 8, 9, 11, 12, 13, 14, 15, 16];
  it('a line price has gone through ends at the break, says so in words and carries a mark there', () => {
    const trend = trendLines([], bars(THROUGH), { currentTime: at(17) });
    const resist = line(trend, 'trend_resist');
    expect(resist.broken).toBe(at(11));
    expect(resist.points.at(-1).time).toBe(at(11));   // never projected on past the break
    expect(trend.notes.join(' ')).toContain('price above this line since 12:00; the line ends there.');
    const [mark] = trendBreakMarkers({ lines: [resist] });
    expect(mark).toMatchObject({ time: at(11), position: 'atPriceMiddle', price: resist.points.at(-1).value, text: 'trend broke' });
    expect(trendBreakMarkers({ lines: [resist] }, { labels: false })[0].text).toBe('');
  });

  it('after a break the next line comes from the newer confirmed swings', () => {
    const newer = [...THROUGH, 15, 20, 15, 14, 15, 22, 15, 14, 15];
    const resist = line(trendLines([], bars(newer)), 'trend_resist');
    expect(resist.anchors).toEqual([at(18), at(22)]);
    expect(resist.broken).toBeNull();
    expect(resist.points.at(-1).time).toBe(at(25));
  });

  it('with only a broken line, or no two swings, it says there is no current line in plain words', () => {
    const onlyHighs = bars(THROUGH).map(c => ({ ...c, low: 1 }));   // no swing low
    const broken = trendLines([], onlyHighs);
    expect(broken.lines.map(l => l.id)).toEqual(['trend_resist']);
    expect(broken.reason).toMatch(/^No current trend line yet/);
    expect(trendLines([], bars([1, 2, 3, 4, 5, 6, 7, 8])).reason).toMatch(/^No current trend line yet/);
  });

  it('a break on another day names the day; a daily chart names only the day', () => {
    const later = [...bars(THROUGH), { time: at(16) + 86_400, open: 16, high: 17, low: 16, close: 16.5 }];
    expect(trendLines([], later).notes.join(' ')).toContain('since 6 Nov 12:00');
    expect(trendLines([], bars(THROUGH), { daily: true }).notes.join(' ')).toContain('since 6 Nov;');
  });

  it('a main line through the same two swings as the short line is drawn and named once', () => {
    const wide = [1, 2, 3, 4, 5, 6, 20, 6, 5, 4, 3, 2, 1, 2, 3, 4, 5, 6, 18, 6, 5, 4, 3, 2, 1, 2];
    const trend = trendLines([], bars(wide));
    expect(line(trend, 'trend_resist').anchors).toEqual([at(6), at(18)]);
    expect(line(trend, 'trend_main_resist')).toBeUndefined();   // old code: two lines on top of each other, named twice
    expect(trend.notes.filter(n => /resistance/.test(n))).toHaveLength(1);
  });

  it('trend lines can never be read as the Supertrend: not solid, not its blue / orange, main thicker than short', () => {
    for (const style of Object.values(TREND_LINE_STYLE)) {
      expect(style.lineStyle).not.toBe(0);   // old code: main lines solid, like the Supertrend
      expect(['up', 'down']).not.toContain(style.tone);   // old code: both the Supertrend's tones
    }
    expect(TREND_LINE_STYLE.trend_main_support.lineWidth).toBeGreaterThan(TREND_LINE_STYLE.trend_support.lineWidth);
    expect(TREND_LINE_STYLE.trend_support.lineStyle).toBe(2);   // dashed: a dot pattern closes up on a short zoomed-out line
  });
});

describe('zoom and pan', () => {
  const { schedule, calendar, staleSeconds } = configContext();
  const config = { schedule, calendar, staleSeconds, rules: {} };
  const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
  const derive = visible => deriveChart({ payload: { candles: [...NIFTY, { time: FORMING_1415, open: 24807, high: 24832, low: 24787, close: 24827 }], levels: {}, is_index: true, source: 'kite' },
    timeframe: '15minute', nowSec: at(20) + 660, config, view, groupsOn: LEVEL_GROUPS_DEFAULT, visible }).trend;

  it('an option premium chart draws none and says the lines belong to the underlying; its underlying view still draws them', () => {
    const on = basis => deriveChart({ payload: { candles: [...NIFTY], levels: {} },
      timeframe: '15minute', nowSec: at(20) + 660, config, view: { ...view, option: true, basis }, groupsOn: LEVEL_GROUPS_DEFAULT, visible: null }).trend;
    expect(on('premium').lines).toEqual([]);
    expect(on('premium').reason).toContain('underlying');
    expect(on('spot').reason).not.toContain('Drawn on the underlying only');
  });

  it('the lines are the same at every zoom: they come from everything loaded, not the swings in view', () => {
    const whole = derive(null);
    expect(whole.lines.length).toBeGreaterThan(0);
    expect(derive({ from: at(16), to: at(20) })).toEqual(whole);   // old code: no two swings in this view, no line
    expect(derive({ from: at(10), to: at(14) })).toEqual(whole);
  });

  it('the deriving reads the forming bar, so the line reaches it on the chart too', () => {
    expect(line(derive(null), 'trend_support').points.at(-1).time).toBe(FORMING_1415);
  });

  it('a repaint keeps the forming candle, so the bars never shrink and the window does not move', () => {
    const closed = bars([1, 2, 3]);
    const live = { time: at(3), open: 3, high: 4, low: 2, close: 3.5 };
    expect(candlesToPaint(closed, live).map(c => c.time)).toEqual([at(0), at(1), at(2), at(3)]);   // old code: the closed bars alone
    expect(candlesToPaint(closed, null)).toBe(closed);
    expect(candlesToPaint(closed, { ...live, time: at(2) })).toBe(closed);   // that bar has closed: the read's bar is the truth
    expect(formingToDraw(closed, { ...live, close: null })).toBeNull();
  });

  const scaleOf = from => {
    const state = { range: { from, to: 100 } };
    return { state, chart: { timeScale: () => ({ getVisibleLogicalRange: () => state.range, setVisibleLogicalRange: r => { state.range = r; } }) } };
  };
  it('the zoom buttons change the window and keep its right edge, where the current candle is', () => {
    const { state, chart } = scaleOf(50);
    expect(zoomChart(chart, 'in')).toBe(true);
    expect(state.range.to).toBe(100);
    expect(state.range.to - state.range.from).toBeLessThan(50);
    zoomChart(chart, 'out');
    zoomChart(chart, 'out');
    expect(state.range.to).toBe(100);
    expect(state.range.to - state.range.from).toBeGreaterThan(50);
    expect(zoomChart(null, 'in')).toBe(false);
  });

  it('Fit goes back to the selected range, with older pages left of it', () => {
    const times = [at(0), at(1), at(2), at(3), at(4)];
    expect(defaultWindow(times, at(2), 4)).toEqual({ from: 2, to: 8 });
    expect(defaultWindow(times, Number.NaN, 4)).toBeNull();
    expect(defaultWindow([], at(2), 4)).toBeNull();
    expect(defaultWindow(times, at(9), 4)).toBeNull();
  });

  it('R on a focused chart uses the same reset as the Fit button', () => {
    const listeners = {}, docListeners = {};
    const container = { style: {}, classList: { add() {}, remove() {} }, setAttribute() {}, appendChild() {}, contains: () => true,
      addEventListener: (n, f) => { listeners[n] = f; }, removeEventListener() {} };
    const doc = { createElement: () => ({ setAttribute() {}, remove() {} }), addEventListener: (n, f) => { docListeners[n] = f; }, removeEventListener() {} };
    let resets = 0;
    wireChartInteraction({ timeScale: () => ({}) }, container, { doc, storage: { getItem: () => null, setItem() {} }, setTimer: () => 0, clearTimer() {}, reset: () => { resets += 1; } });
    listeners.mousedown();
    docListeners.keydown({ key: 'r', target: { tagName: 'DIV' }, preventDefault() {} });
    expect(resets).toBe(1);
  });
});

describe('an idea\'s stop in plain words', () => {
  const idea = (strike, inv, price) => ({ id: strike, symbol: 'NIFTY', kind: 'OPTION', status: 'ACTIVE', underlying_invalidation: inv, underlying_price: price,
    contract: { display_name: `NIFTY 17th w NOV ${strike} CE`, tradingsymbol: `NIFTY26N17${strike}CE`, strike_display: String(strike), option_type: 'CE' } });
  const ideas = [idea(24500, 24486.13, 24600), idea(24700, 24514.2, 24650)];

  it('two ideas\' lines say whose they are, on the line and in its tooltip', () => {
    const lines = ideaLevelsFor('NIFTY', ideas);
    expect(lines.map(l => l.title)).toEqual(['Idea stop 24,486.13 · 24500 CE', 'Idea trigger 24,600 · 24500 CE', 'Idea stop 24,514.2 · 24700 CE', 'Idea trigger 24,650 · 24700 CE']);
    expect(lines[0].source).toBe('Stop on NIFTY for idea NIFTY 17th w NOV 24500 CE; not your trade');
    expect(lines.some(l => /invalidation/i.test(`${l.title} ${l.source}`))).toBe(false);   // old code: 'INVALIDATION 24,486.13', twice alike
  });

  it('a contract with no strike still tells the lines apart by its name', () => {
    const [l] = ideaLevelsFor('NIFTY', [{ symbol: 'NIFTY', status: 'ACTIVE', kind: 'OPTION', underlying_invalidation: 24000, contract: { tradingsymbol: 'NIFTY26N1724500CE' } }]);
    expect(l.title).toBe('Idea stop 24,000 · NIFTY26N1724500CE');
  });

  it('your trade\'s rule line on the underlying uses the same words, and its absence too', () => {
    const trade = { tradingsymbol: 'NIFTY26O1325200CE', underlying: 'NIFTY', levels: { underlying_invalidation: 25110 } };
    const { lines } = tradeLines(trade, [], { basis: 'underlying' });
    expect(lines[0]).toMatchObject({ title: 'Rule stop on NIFTY 25,110.00', owner: 'mia', source: 'Stop on NIFTY from the rule for your trade NIFTY26O1325200CE; not a stop you placed' });
    const none = tradeLines({ ...trade, levels: {} }, [], { basis: 'underlying' });
    expect(none.notes[0]).toBe('No stop on NIFTY in your trade record for this trade: not drawn.');
  });
});
