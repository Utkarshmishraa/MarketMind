// T-2507 C (design 8.2 Trades > History): History has its own strip (Net this period, Win rate, Average win / loss, Worst
// day, Trades), not a copy of Today's, and opens on this week on a weekend or a holiday (the served session calendar).
import {describe, expect, it} from 'vitest';
import {historyFigures, historyKpis, ruleBreaks, tradesKpis} from '../components/personal/trades-kpis.jsx';
import {defaultRange} from '../lib/personal-trades.js';

const leg = (id, day, net, extra = {}) => ({id, kind: 'closed', p: {id, status: 'CLOSED', exit_at: `${day}T11:00:00+05:30`, net_since_entry: net, stop: 1, review: {checks: []}, ...extra}});
const lanes = {open: [], carried: [], closedToday: [leg('a', '2026-10-30', 1200)],
  earlier: [leg('b', '2026-10-28', -800), leg('c', '2026-10-28', -400), leg('d', '2026-10-27', 600), leg('e', '2026-10-27', null),
    leg('h', '2026-10-26', 999, {close_kind: 'SOLD_FROM_HOLDINGS'})]};

describe('Trades > History KPIs', () => {
  it('sums the Tracker nets of the range; a trade without a net is counted apart; a holdings sale is not a trade', () => {
    expect(historyFigures([...lanes.closedToday, ...lanes.earlier])).toEqual({count: 5, unknown: 1, net: 600, wins: 2, losses: 2,
      avgWin: 900, avgLoss: -600, worstDay: {day: '2026-10-28', net: -1200}});
  });
  it('is five tiles of its own, in words', () => {
    const k = historyKpis({lanes, ctx: {}, range: {from: '2026-10-26', to: '2026-10-30'}});
    expect(k.map(t => t.label)).toEqual(['Net this period', 'Win rate', 'Average win / loss', 'Worst day', 'Trades']);
    expect(k[0]).toMatchObject({value: '+₹600', change: '26 Oct – 30 Oct · 1 without a net yet (not added)'});
    expect(k[1]).toMatchObject({value: '50%', change: '2 won of 4'});
    expect(k[2]).toMatchObject({value: '₹900 / −₹600', change: 'a win is 1.5× a loss'});
    expect(k[3]).toMatchObject({value: '−₹1,200', change: 'Wed 28 Oct'});
    expect(k[4].value).toBe('5');
    expect(k.map(t => t.label)).not.toEqual(tradesKpis({lanes, ctx: {}, strip: {}}).map(t => t.label));
  });
  it('says no trades and an unreadable range in words, never ₹0', () => {
    const empty = historyKpis({lanes: {}, ctx: {}, range: null});
    expect(empty.map(t => t.value)).toEqual(['No trades', 'No trades', 'No trades', 'No trades', '0']);
    expect(historyKpis({lanes: {}, ctx: {}, error: 'HTTP 502'})[0].reason).toBe('closed trades not readable (HTTP 502)');
  });
  it('names the rules broken in the range', () => {
    const broken = leg('x', '2026-10-28', -50, {review: {checks: [{id: 'exitStop', label: 'Exit at or before the stop', status: 'BROKEN'}]}});
    expect(ruleBreaks({earlier: [broken, leg('y', '2026-10-28', 5, {stop: null})]}, {}, 'history')).toEqual([{name: 'Exit past stop', n: 1}, {name: 'No stop', n: 1}]);
  });
});

describe('History default range (this week on a weekend or holiday)', () => {
  const days = {days: {'2026-10-24': 'WEEKEND', '2026-10-25': 'WEEKEND', '2026-10-26': 'OPEN', '2026-10-27': 'OPEN', '2026-10-28': 'OPEN', '2026-10-29': 'OPEN',
    '2026-10-30': 'OPEN', '2026-10-31': 'WEEKEND', '2026-11-01': 'WEEKEND', '2026-11-09': 'OPEN', '2026-11-10': 'HOLIDAY'}};
  it('a session day keeps the last 30 days', () => {
    expect(defaultRange(Date.parse('2026-10-30T10:00:00+05:30'), days)).toEqual({from: '2026-09-30', to: '2026-10-30'});
  });
  it('a Saturday, a Sunday or a holiday opens on this week from Monday', () => {
    expect(defaultRange(Date.parse('2026-10-31T10:00:00+05:30'), days)).toEqual({from: '2026-10-26', to: '2026-10-31'});
    expect(defaultRange(Date.parse('2026-11-01T10:00:00+05:30'), days)).toEqual({from: '2026-10-26', to: '2026-11-01'});
    expect(defaultRange(Date.parse('2026-11-10T10:00:00+05:30'), days)).toEqual({from: '2026-11-09', to: '2026-11-10'});   // 8 Nov not covered: the walk stops
  });
});
