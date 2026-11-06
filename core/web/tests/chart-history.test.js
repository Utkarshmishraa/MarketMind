// Live chart history helpers: valid range/timeframe combinations, scroll-back trigger, level groups, weekly aggregation.
import { describe, expect, it } from 'vitest';
import {
  RANGES, TIMEFRAMES, RANGE_TIMEFRAMES, allowedTimeframes, isValidCombo, timeframeForRange, serverInterval, aggregateWeeks,
  mergeCandles, needsOlder, buildLevelLines, ideaLevelsFor, seriesPoints, LEVEL_GROUPS, LEVEL_GROUPS_DEFAULT, CHART_DEFAULT,
  DEFAULT_TIMEFRAME, sessionHighLow,
} from '../lib/chart-history';

describe('range and timeframe combinations', () => {
  it('offers every requested range and timeframe', () => {
    expect(RANGES.map(r => r.id)).toEqual(['1D', '5D', '1M', '3M', '6M', '1Y', '5Y', 'MAX']);
    expect(TIMEFRAMES.map(t => t.label)).toEqual(['1m', '5m', '15m', '1h', '1D', '1W']);
  });
  it('only offers combinations that Kite history can serve', () => {
    expect(isValidCombo('1D', 'minute')).toBe(true);
    expect(isValidCombo('1Y', 'minute')).toBe(false);
    expect(isValidCombo('MAX', '5minute')).toBe(false);
    expect(allowedTimeframes('5Y')).toEqual(['day', 'week']);
    for (const r of RANGES) expect(RANGE_TIMEFRAMES[r.id].length).toBeGreaterThan(0);
  });
  it('keeps the timeframe across ranges when valid, else uses the range default', () => {
    expect(timeframeForRange('5D', '15minute')).toBe('15minute');
    expect(timeframeForRange('5Y', '5minute')).toBe('week');
    expect(timeframeForRange('1D', 'week')).toBe('15minute');   // T-1947: 1D falls back to 15-minute candles
  });
  it('week is built from day candles', () => {
    expect(serverInterval('week')).toBe('day');
    expect(serverInterval('5minute')).toBe('5minute');
  });
});

describe('scroll-back', () => {
  it('asks for older candles only near the left edge and never twice at once', () => {
    expect(needsOlder({ from: 3, to: 80 })).toBe(true);
    expect(needsOlder({ from: 60, to: 140 })).toBe(false);
    expect(needsOlder({ from: 3, to: 80 }, { loading: true })).toBe(false);
    expect(needsOlder({ from: 3, to: 80 }, { exhausted: true })).toBe(false);
    expect(needsOlder(null)).toBe(false);
  });
  it('merges pages by time, newer rows win', () => {
    const m = mergeCandles([{ time: 1, close: 1 }, { time: 2, close: 2 }], [{ time: 2, close: 9 }, { time: 3, close: 3 }]);
    expect(m.map(c => [c.time, c.close])).toEqual([[1, 1], [2, 9], [3, 3]]);
  });
  it('aggregates day candles into IST weeks', () => {
    const day = (y, m, d, o, h, l, c) => ({ time: Date.UTC(y, m - 1, d, 3, 45) / 1000, open: o, high: h, low: l, close: c, volume: 10 });
    const w = aggregateWeeks([day(2026, 9, 28, 1, 5, 0, 2), day(2026, 9, 29, 2, 9, 1, 3), day(2026, 10, 5, 3, 4, 2, 3.5)]);
    expect(w).toHaveLength(2);
    expect(w[0]).toMatchObject({ open: 1, high: 9, low: 0, close: 3, volume: 20 });
  });
});

describe('level lines', () => {
  const levels = { pdh: 110, pdl: 90, pdc: 100, or_high: 105, or_low: 98, high_20d: 120, low_20d: 80, high_52w: 150, low_52w: 60,
    swings: [{ kind: 'swing_high', time: 10, price: 112 }, { kind: 'swing_low', time: 11, price: 95 }, { kind: 'swing_high', time: 500, price: 130 }] };
  it('labels every requested group with distinct styles', () => {
    const lines = buildLevelLines(levels, { candles: [] });
    const labels = lines.map(l => l.title);
    ['PDH', 'PDL', 'PDC', 'ORH', 'ORL', '20D H', '20D L', '52W H', '52W L', 'SWING H', 'SWING L'].forEach(k => expect(labels.some(t => t.startsWith(k + ' '))).toBe(true));
    // T-845: a swing low never reads as a stop-loss ('SL 95.00' next to the trade's stop)
    expect(labels.some(t => /^S[LH] /.test(t))).toBe(false);
    expect(new Set(lines.map(l => l.group))).toEqual(new Set(['prev', 'orb', 'long', 'swing']));
    // T-1486: one neutral tone; each group has its own dash pattern (prev solid, OR dashed, swing dotted, 20D / 52W long dash)
    expect(new Set(lines.map(l => l.color)).size).toBe(1);
    const dash = new Map(lines.map(l => [l.group, l.lineStyle]));
    expect(new Set(lines.map(l => `${l.group}|${l.lineStyle}`)).size).toBe(dash.size);
    expect(new Set(dash.values()).size).toBe(4);
    expect(LEVEL_GROUPS.map(g => g.id)).toEqual(['prev', 'day', 'orb', 'swing', 'trend', 'long', 'range', 'idea']);   // T-1947: the session's high / low   // T-1029: trend lines (drawn as their own series)
  });
  it('recomputes swings and range high/low for the visible range', () => {
    const candles = [{ time: 10, high: 112, low: 100 }, { time: 11, high: 108, low: 95 }, { time: 500, high: 130, low: 99 }];
    const early = buildLevelLines(levels, { candles, visible: { from: 0, to: 20 } });
    expect(early.filter(l => l.group === 'swing').map(l => l.price).sort()).toEqual([112, 95]);
    expect(early.filter(l => l.group === 'range').map(l => l.price).sort((a, b) => a - b)).toEqual([95, 112]);
    const late = buildLevelLines(levels, { candles, visible: { from: 400, to: 600 } });
    expect(late.filter(l => l.group === 'swing').map(l => l.price)).toEqual([130]);
  });
  it('skips missing levels without drawing NaN lines', () => {
    expect(buildLevelLines({}, { candles: [] })).toEqual([]);
    expect(buildLevelLines({ pdh: null, pdl: undefined, pdc: 'x' }, {})).toEqual([]);
  });
  it('adds entry / stop / targets of this symbol only; option ideas give only the spot invalidation', () => {
    const ideas = [
      { id: 1, status: 'ACTIVE', symbol: 'RELIANCE', kind: 'STOCK', side: 'BUY', entry: 1300, stop: 1280, targets: [1330, 1350, 1380, 1400] },
      { id: 2, status: 'ACTIVE', symbol: 'INFY', kind: 'STOCK', entry: 1500, stop: 1480, targets: [1530] },
      { id: 3, status: 'ACTIVE', symbol: 'NIFTY', kind: 'OPTION', entry: 120, stop: 80, targets: [160], underlying_invalidation: 24500 },
    ];
    const rel = ideaLevelsFor('NSE:RELIANCE', ideas);
    expect(rel.map(l => l.price)).toEqual([1300, 1280, 1330, 1350, 1380]);
    expect(rel[0].title).toContain('ENTRY');
    expect(rel.every(l => l.group === 'idea')).toBe(true);
    expect(ideaLevelsFor('NIFTY', ideas).map(l => l.price)).toEqual([24500]);
    expect(ideaLevelsFor('TCS', ideas)).toEqual([]);
  });
  it('T-3096: two stock ideas on one symbol keep their own line ids (the API sends idea_id)', () => {
    const idea = idea_id => ({ idea_id, status: 'ACTIVE', symbol: 'RELIANCE', kind: 'STOCK', side: 'BUY', entry: 1300, stop: 1280, targets: [1330] });
    const ids = ideaLevelsFor('RELIANCE', [idea('a1'), idea('b2')]).map(l => l.id);
    expect(new Set(ids).size).toBe(6);
    expect(ids.join(' ')).not.toContain('undefined');
    expect(ids).toContain('idea:ea1:1300');
  });
  it('series points skip undefined indicator values', () => {
    expect(seriesPoints([{ time: 1 }, { time: 2 }, { time: 3 }], [null, 5, 6])).toEqual([{ time: 2, value: 5 }, { time: 3, value: 6 }]);
  });
  it('option premium levels are drawn only for their exact contract, never on the underlying', () => {
    const idea = {id: 'fixture', status: 'ACTIVE', symbol: 'LICHSGFIN', kind: 'OPTION', entry: 17.25, stop: 14.1,
      targets: [19.5, 21.55, 23.75], underlying_invalidation: 510.12,
      contract: {tradingsymbol: 'LICHSGFIN26NOV500PE'}};
    expect(ideaLevelsFor('LICHSGFIN26NOV500PE', [idea]).map(line => line.price)).toEqual([17.25, 14.1, 19.5, 21.55, 23.75]);
    expect(ideaLevelsFor('LICHSGFIN', [idea]).map(line => line.price)).toEqual([510.12]);
    expect(ideaLevelsFor('OTHER26NOV500PE', [idea])).toEqual([]);
  });
});

// T-1947 (owner 26 Oct): the chart opens on 15-minute candles and marks the next day's levels to watch from the data it
// already has (previous day high / low / close from the server levels, the shown session's high / low from its candles,
// the idea's entry / stop / targets), each labelled with where it comes from. Fails on the old code (5-minute default,
// no session high / low, no source).
describe('T-1947 default timeframe and the levels to watch', () => {
  const at = (hms, day = '2026-10-08') => Math.floor(Date.parse(`${day}T${hms}+05:30`) / 1000);
  const bar = (t, high, low) => ({ time: t, open: low, high, low, close: high, volume: 1 });
  const candles = [bar(at('15:15:00', '2026-10-07'), 990, 900), bar(at('09:15:00'), 1010, 1001), bar(at('09:30:00'), 1024.5, 1004), bar(at('09:45:00'), 1012, 998.25)];
  it('opens 1D on 15-minute candles and keeps 15m as the 1D fallback', () => {
    expect(CHART_DEFAULT).toEqual({ range: '1D', timeframe: '15minute' });
    expect(DEFAULT_TIMEFRAME['1D']).toBe('15minute');
    expect(isValidCombo(CHART_DEFAULT.range, CHART_DEFAULT.timeframe)).toBe(true);
    expect(LEVEL_GROUPS_DEFAULT.prev && LEVEL_GROUPS_DEFAULT.day && LEVEL_GROUPS_DEFAULT.idea).toBe(true);
  });
  it('takes the high and low of the newest session only (or the named one)', () => {
    expect(sessionHighLow(candles)).toEqual({ session: '2026-10-08', high: 1024.5, low: 998.25 });
    expect(sessionHighLow(candles, '2026-10-07')).toEqual({ session: '2026-10-07', high: 990, low: 900 });
    expect(sessionHighLow([], null)).toBeNull();
    expect(sessionHighLow(candles, '2026-10-09')).toBeNull();
  });
  it('maps previous day, session and idea levels to labelled lines with their source and date', () => {
    const lines = buildLevelLines({ pdh: 995, pdl: 890, pdc: 950, prev_session: '2026-10-07', session: '2026-10-08' },
      { candles, symbol: 'RELIANCE', ideas: [{ id: 7, status: 'ACTIVE', symbol: 'RELIANCE', side: 'BUY', entry: 1015, stop: 1000, targets: [1030, 1045] }] });
    const by = Object.fromEntries(lines.map(l => [l.title.split(' ').slice(0, -1).join(' '), l]));
    expect(lines.map(l => l.title)).toEqual(expect.arrayContaining(['PDH 995', 'PDL 890', 'PDC 950', 'DAY H 1,024.5', 'DAY L 998.25',
      'BUY ENTRY 1,015', 'STOP 1,000', 'T1 1,030', 'T2 1,045']));
    expect(by.PDH.source).toBe('previous session 7 Oct · chart candles');
    expect(by['DAY H']).toMatchObject({ group: 'day', price: 1024.5, source: 'session 8 Oct · closed candles · watch next session' });
    expect(by['DAY L']).toMatchObject({ group: 'day', price: 998.25 });
    expect(by['DAY H'].lineWidth).toBeGreaterThan(by.PDH.lineWidth);   // told apart from PDH / PDL by weight
  });
});
