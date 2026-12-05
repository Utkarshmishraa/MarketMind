// T-521 Live chart readability (user 9 Oct 2026): "Show:" toggles and no doubled chart text.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  SHOW_DEFAULT, SHOW_GROUPS, drawnLines, drawnMarkers, sessionDividers, dividerUnit, labelledLineIds, paintPriceLines, priceLineOptions,
} from '../components/chart/display.js';
import { fillMarkers } from '../components/chart/trade-marks.js';
import { istDate as istDateOf } from '../components/chart/model.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const LINES = [
  { id: 'pdh', group: 'prev', title: 'PDH 400', price: 400, color: '#f2b544', lineWidth: 1, lineStyle: 2 },
  { id: 'orh', group: 'or', title: 'ORH 259.8', price: 259.8, color: '#5bc0eb', lineWidth: 1, lineStyle: 2 },
  { id: 'idea', group: 'idea', title: 'IDEA ENTRY 250', price: 250, color: '#9b8cff', lineWidth: 1, lineStyle: 0 },
  { id: 'mine:avg', group: 'mine', title: 'MY OPEN AVG 250.95', price: 250.95, color: '#ffffff', lineWidth: 2, lineStyle: 0 },
  { id: 'mine:t1', group: 'mine', title: 'MY T1 205.00', price: 205, color: '#3fb950', lineWidth: 1, lineStyle: 2 },
];
const MARKERS = [{ time: 1, position: 'atPriceMiddle', price: 247.35, shape: 'arrowUp', color: '#79b8ff', text: 'BUY 65 @ 247.35 09:17:34' }];

/** A stand-in for a lightweight-charts series that counts price lines created, removed and still on the chart. */
function mockSeries() {
  const live = new Set();
  let created = 0, removed = 0, n = 0;
  return {
    createPriceLine(opts) { const h = { id: ++n, opts }; live.add(h); created += 1; return h; },
    removePriceLine(h) { if (!live.delete(h)) throw new Error('not on this series'); removed += 1; },
    get created() { return created; }, get removed() { return removed; }, get live() { return [...live]; },
  };
}

describe('T-1147 Sessions switch (owner 20 Oct: scrolling back fills the chart with SESSION markers)', () => {
  const day = t => `2026-10-${String(Math.floor(t / 100)).padStart(2, '0')}`;
  const closed = [1601, 1602, 1701, 1702, 1901].map(time => ({ time }));
  it('one marker at the first candle of each earlier day, none when Sessions is off, no text when Labels is off', () => {
    expect(sessionDividers(closed, day, SHOW_DEFAULT).map(m => [m.time, m.text])).toEqual([[1701, 'Sat 17 Oct'], [1901, 'Mon 19 Oct']]);
    expect(sessionDividers(closed, day, { ...SHOW_DEFAULT, sessions: false })).toEqual([]);
    expect(sessionDividers(closed, day, { ...SHOW_DEFAULT, labels: false }).map(m => m.text)).toEqual(['', '']);
  });
  it('the unit grows with the loaded span or the timeframe, whichever is bigger', () => {
    expect(dividerUnit(3, '5minute')).toBe('day');
    expect(dividerUnit(25, '5minute')).toBe('week');      // scrolled back a month of 5-minute candles
    expect(dividerUnit(120, '15minute')).toBe('month');
    expect(dividerUnit(3, 'day')).toBe('month');           // day candles never get a marker per day
    expect(dividerUnit(900, 'day')).toBe('year');
    // 25 trading days of IST dates -> one WEEK marker per new Monday-week, never 24 SESSION markers
    const dates = [];
    for (let d = 1; dates.length < 25; d += 1) { const w = new Date(Date.UTC(2026, 8, d)).getUTCDay(); if (w && w < 6) dates.push(`2026-09-${String(d).padStart(2, '0')}`); }
    const bars = dates.flatMap((date, i) => [0, 1].map(k => ({ time: i * 100 + k, date })));
    const marks = sessionDividers(bars, t => bars.find(b => b.time === t).date, SHOW_DEFAULT, '5minute');
    expect(marks.every(m => m.text.startsWith('WEEK '))).toBe(true);
    expect(marks.length).toBeLessThanOrEqual(5);
  });
});

describe('T-521 "Show:" toggles', () => {
  it('T-1510: Show keeps only Labels and Sessions (the Levels / Indicators master switches duplicated the groups)', () => {
    expect(SHOW_GROUPS.map(g => g.label)).toEqual(['Labels', 'Sessions']);
    expect(SHOW_DEFAULT).toEqual({ ideas: true, mine: true, labels: true, sessions: true });
  });
  it('T-1510: core levels (ideas + the rule levels of your trade) and Your levels switch apart; market levels follow their groups', () => {
    const lines = [...LINES, { id: 'mine:stop', group: 'mine', owner: 'mia', title: 'core STOP AT ENTRY 200', price: 200 }];
    expect(drawnLines(lines, SHOW_DEFAULT).map(l => l.id)).toEqual(lines.map(l => l.id));
    expect(drawnLines(lines, { ...SHOW_DEFAULT, ideas: false }).map(l => l.id)).toEqual(['pdh', 'orh', 'mine:avg', 'mine:t1']);
    expect(drawnLines(lines, { ...SHOW_DEFAULT, mine: false }).map(l => l.id)).toEqual(['pdh', 'orh', 'idea', 'mine:stop']);
    expect(drawnLines(lines, { ...SHOW_DEFAULT, ideas: false, mine: false }).map(l => l.id)).toEqual(['pdh', 'orh']);
  });
  it('My trades off removes the fill markers; Labels off keeps the arrows without text', () => {
    expect(drawnMarkers(MARKERS, SHOW_DEFAULT)).toEqual(MARKERS);
    expect(drawnMarkers(MARKERS, { ...SHOW_DEFAULT, mine: false })).toEqual([]);
    const bare = drawnMarkers(MARKERS, { ...SHOW_DEFAULT, labels: false });
    expect(bare).toHaveLength(1);
    expect(bare[0]).toMatchObject({ shape: 'arrowUp', price: 247.35, text: '' });
    expect(MARKERS[0].text).not.toBe('');   // the input is not mutated
  });
  it('T-1051: market levels draw no title on the canvas; idea and my-trade lines keep theirs unless Labels is off', () => {
    expect(priceLineOptions(LINES[0], SHOW_DEFAULT)).toMatchObject({ price: 400, title: '', axisLabelVisible: true });
    const mine = LINES.find(l => l.group === 'mine');
    expect(priceLineOptions(mine, SHOW_DEFAULT).title).toBe(mine.title);
    expect(priceLineOptions(mine, { ...SHOW_DEFAULT, labels: false }).title).toBe('');
    expect(priceLineOptions(LINES[0], SHOW_DEFAULT, false).axisLabelVisible).toBe(false);
  });
  it('T-1051: only the three market levels nearest the last price keep an axis label (personal lines always do)', () => {
    const levels = [100, 200, 300, 400, 500].map(p => ({ id: `l${p}`, group: 'prev', title: `L ${p}`, price: p }));
    const ids = labelledLineIds([...levels, { id: 'mine', group: 'mine', title: 'MY T1', price: 900 }], 310);
    expect([...ids].sort()).toEqual(['l200', 'l300', 'l400', 'mine']);
  });
  it('T-4311 item 5: one axis tag per distinct price (last price, high and close at one price tag once)', () => {
    const same = [{ id: 'close', group: 'prev', title: 'PDC', price: 25514.3 }, { id: 'high', group: 'range', title: 'High', price: 25514.3 },
      { id: 'last', group: 'prev', title: 'Last', price: 25514.3 }, { id: 'pdl', group: 'prev', title: 'PDL', price: 25400 }];
    const ids = labelledLineIds([...same, { id: 'mine', group: 'mine', title: 'MY AVG', price: 25400 }], 25510);
    expect([...ids].sort()).toEqual(['close', 'mine']);   // 25514.30 once; 25400 is the trade line's (pdl shares its price)
  });
});

describe('T-521 price lines do not accumulate or double across repaints', () => {
  it('each repaint removes the previous lines before creating new ones: one line per level, every time', () => {
    const s = mockSeries();
    let handles = [];
    for (let poll = 1; poll <= 5; poll += 1) {
      handles = paintPriceLines(s, handles, LINES, SHOW_DEFAULT);
      expect(s.live).toHaveLength(LINES.length);
      expect(s.created).toBe(LINES.length * poll);
      expect(s.removed).toBe(LINES.length * (poll - 1));
    }
    const titles = s.live.map(h => h.opts.title).filter(Boolean);
    expect(new Set(titles).size).toBe(titles.length);   // no title drawn twice
  });
  it('toggling a group off and on again removes and restores exactly its lines, without refetching', () => {
    const s = mockSeries();
    let handles = paintPriceLines(s, [], LINES, SHOW_DEFAULT);
    handles = paintPriceLines(s, handles, LINES, { ...SHOW_DEFAULT, ideas: false, mine: false });
    expect(s.live.map(h => h.opts.price)).toEqual(LINES.filter(l => !['idea', 'mine'].includes(l.group)).map(l => l.price));   // market lines only
    handles = paintPriceLines(s, handles, LINES, SHOW_DEFAULT);
    expect(s.live.map(h => h.opts.title).filter(Boolean)).toEqual(['IDEA ENTRY 250', 'MY OPEN AVG 250.95', 'MY T1 205.00']);   // personal lines keep titles
    handles = paintPriceLines(s, handles, LINES, { ...SHOW_DEFAULT, labels: false });
    expect(s.live).toHaveLength(LINES.length);
    expect(s.live.every(h => h.opts.title === '')).toBe(true);
    expect(handles).toHaveLength(LINES.length);
  });
  it('a handle the chart already dropped does not stop the repaint', () => {
    const s = mockSeries();
    const stale = [{ id: 'gone' }];
    expect(() => paintPriceLines(s, stale, LINES, SHOW_DEFAULT)).not.toThrow();
    expect(s.live).toHaveLength(LINES.length);
  });
  it('the live chart creates price lines through paintPriceLines and combines trade markers with session dividers', () => {
    const src = readFileSync(path.join(here, '../components/chart/use-chart-canvas.js'), 'utf8');
    // one owner of price lines: the canvas never creates one itself (paintPriceLines above is the only way)
    expect(src.match(/createPriceLine/g) || []).toHaveLength(0);
    expect(src).toMatch(/paintPriceLines\(/);
  });
  it('the markers are the fills, the trend breaks, the session dividers and (Part 9) the alert mark, in time order', async () => {
    // T-3380: the marker list itself (it was a regex over the canvas hook's setMarkers call)
    const { chartMarkers } = await import('../components/chart/use-chart-canvas.js');
    const day1 = Date.parse('2026-11-04T09:15:00+05:30') / 1000, day2 = Date.parse('2026-11-05T09:15:00+05:30') / 1000;
    const closed = [0, 1, 2].flatMap(i => [day1 + i * 300, day2 + i * 300]).sort((a, b) => a - b).map(time => ({ time, close: 100 }));
    const d = { closed, markers: [{ time: day2 + 300, position: 'belowBar', shape: 'arrowUp', text: 'BUY 75' }],
      trend: { lines: [{ id: 'trendUp', broken: day1 + 600, points: [{ time: day1, value: 99 }, { time: day1 + 600, value: 101 }] }] } };
    const link = { at: day2 + 620, what: 'activated' };
    const marks = chartMarkers(d, SHOW_DEFAULT, '5minute', link);
    expect(marks.map(m => m.time)).toEqual([...marks.map(m => m.time)].sort((a, b) => a - b));
    expect(marks.find(m => m.text === 'BUY 75')).toBeTruthy();
    expect(marks.find(m => m.text === 'trend broke')?.time).toBe(day1 + 600);
    expect(marks.find(m => /^ACTIVATED /.test(m.text))?.time).toBe(day2 + 600);   // the candle that holds the alert time
    const dividers = sessionDividers(closed, istDateOf, SHOW_DEFAULT, '5minute');
    expect(dividers.length).toBeGreaterThan(0);
    for (const div of dividers) expect(marks).toContainEqual(div);
    expect(chartMarkers(d, SHOW_DEFAULT, '5minute').some(m => /^ACTIVATED /.test(m.text))).toBe(false);   // no link: no alert mark
  });
});

describe('T-521 fill markers: one per candle and side (the doubled text on the live chart)', () => {
  const T0 = 1_760_000_000 - (1_760_000_000 % 300);
  const candles = [0, 1, 2, 3].map(i => ({ time: T0 + i * 300, open: 1, high: 1, low: 1, close: 1 }));
  const trade = { side: 'BUY' };
  it('two buys and two sells inside the same candles give one buy and one sell marker, with total quantity and average', () => {
    const fills = [
      { side: 'BUY', quantity: 65, price: 247.35, sec: T0 + 10 },
      { side: 'BUY', quantity: 65, price: 247.35, sec: T0 + 40 },
      { side: 'SELL', quantity: 65, price: 217.15, sec: T0 + 610 },
      { side: 'SELL', quantity: 100, price: 217.15, sec: T0 + 610 },
    ];
    const m = fillMarkers(fills, candles, trade);
    expect(m).toHaveLength(2);
    expect(m[0]).toMatchObject({ time: T0, shape: 'arrowUp', price: 247.35 });
    expect(m[0].text).toMatch(/^BUY 130 @ avg 247\.35 \(2 fills\) \d\d:\d\d:\d\d–\d\d:\d\d:\d\d$/);
    expect(m[1]).toMatchObject({ time: T0 + 600, shape: 'arrowDown', price: 217.15 });
    expect(m[1].text).toMatch(/^exit SELL 165 @ avg 217\.15 \(2 fills\) \d\d:\d\d:\d\d$/);   // same second: one time
    const texts = m.map(x => `${x.time}|${x.text}`);
    expect(new Set(texts).size).toBe(texts.length);
  });
  it('fills in different candles stay separate markers', () => {
    const fills = [{ side: 'BUY', quantity: 40, price: 100, sec: T0 + 5 }, { side: 'BUY', quantity: 25, price: 101, sec: T0 + 305 }];
    const m = fillMarkers(fills, candles, trade);
    expect(m.map(x => x.time)).toEqual([T0, T0 + 300]);
    expect(m[0].text).toMatch(/^BUY 40 @ 100(\.00)? /);
    expect(m[0].text).not.toMatch(/avg|fills/);
  });
});
