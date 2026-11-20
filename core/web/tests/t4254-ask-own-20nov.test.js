// T-4254 / T-4255 / T-4256 (owner 20 Nov 2026, Ask panel): the stop and the next target say how far they are from the price now and
// where a moved stop started; a stop moved to cost says so; a protection leg is a hedge block (what it protects, cost, worth now,
// expiry) with no premium stop or targets. Old code: the stop line was the bare number, a hedge showed index points as its stop.
// SIMULATED rows; no fetch.
import {describe, expect, it} from 'vitest';
import {ownCard} from '@/components/ask/ask-own';

const NOW = Date.parse('2026-11-17T04:15:00Z');
const rows = {available: true, source: 'Trades service', rows: [
  {name: 'NIFTY 17th w NOV 25200 CE', symbol: 'N1', entry: 100.81, now: {price: 150.2, word: 'live'}, stop: 125.25, stop_first: 80, target: 168.6, word: 'hold',
    to_stop: {rupees: 24.95, pct: 16.6}, to_target: {rupees: 18.4, pct: 12.3}, targets: []},
  {name: 'PAGEIND NOV 32000 CE', symbol: 'P1', entry: 302.4, now: {price: 185}, stop: 189.6, target: 588.15, word: 'stop hit',
    to_stop: {rupees: -4.6, pct: -2.5}, to_target: {rupees: 403.15, pct: 217.9}, targets: []},
  {name: 'NIFTY JAN 25000 PE', symbol: 'H1', entry: 483.6, now: {price: 261.8}, word: 'protection', targets: [],
    protection: {protects: 'long NIFTY FUT protected by NIFTY JAN 25000 PE', covered_at: 25000, covered_side: 'below', cost: 36270, worth_now: 19635,
      days_to_expiry: 28, expiry: '2027-01-28', future_stop_level: 24810}},
]};
const lines = (b) => Object.fromEntries(b.lines.map((l) => [l.label, [l.value, l.detail]]));

describe('Ask: distances, a stop moved to cost, and hedge blocks', () => {
  it('a stop and a target carry their distance; a passed stop says passed', () => {
    const [a, b] = ownCard({subject: 'own', items: {positions: rows}}, NOW).blocks;
    expect(lines(a).Stop).toEqual(['125.25', 'moved from 80.00 · 24.95 (16.6%) away']);
    expect(lines(a)['Next target']).toEqual(['168.60', '18.40 (12.3%) away']);
    expect(lines(b).Stop[1]).toBe('passed by 4.60');
  });

  it('a protection leg is a hedge block: no stop, no targets, units never mixed', () => {
    const got = lines(ownCard({subject: 'own', items: {positions: rows}}, NOW).blocks[2]);
    expect(Object.keys(got)).toEqual(['Entry', 'Now', 'Protects', 'Paid', 'Worth now', 'Expiry', 'Pair stop']);
    expect(got.Protects[0]).toBe('long NIFTY FUT protected by NIFTY JAN 25000 PE');
    expect(got['Pair stop']).toEqual(['24,810.00', "a level of the future it protects, not this option's price"]);
    expect(got.Expiry).toEqual(['28 trading days', '2027-01-28']);
    // T-4314 (live review 20 Nov 2026: 'Cost +Rs 31,434.00'): a cost is not a plus; the change since is said apart
    expect(got.Paid[0]).toBe('₹36,270.00');
    expect(got['Worth now']).toEqual(['₹19,635.00', '−₹16,635.00 since you paid']);
  });

  // T-4297 (live review 20 Nov 2026: 'how are my open positions' showed no profit or loss)
  it('each position leads with its open P&L and the card has the total', () => {
    const part = {available: true, source: 'Trades service', pnl_total: 2161, rows: [
      {name: 'NIFTY 25400 CE', symbol: 'N1', entry: 100, now: {price: 150}, pnl: 2343, pnl_pct: 12.5, word: 'hold', targets: []},
      {name: 'BAJAJFINSV DEC 1880 CE', symbol: 'B1', entry: 50, now: {price: 48}, pnl: null, pnl_help: 'No price read yet, so no P&L.', word: 'hold', targets: []}]};
    const card = ownCard({subject: 'own', items: {positions: part}}, NOW);
    expect(card.blocks[0].lines[0].label).toBe('P&L');
    expect(card.blocks[0].lines[0].value).toMatch(/2,343/);
    expect(card.blocks[1].lines[0].detail).toBe('No price read yet, so no P&L.');
    expect(card.total.count).toBe(2);
    expect(card.total.value).toMatch(/2,161/);
    expect(ownCard({subject: 'own', items: {positions: {...part, pnl_total: undefined}}}, NOW).total).toBeNull();
  });

  it('a live idea whose stop was moved to cost says so beside the stop', () => {
    const card = ownCard({subject: 'own', items: {live_ideas: {available: true, rows: [
      {idea_id: 'b1', name: 'BANKNIFTY DEC 62700 CE', status: 'ACTIVE', entry: 1446.05, stop: 1446.05, targets: [1699.15],
        stop_note: 'moved to cost (the entry price) from 1,160.00 at 10:17'}]}}}, NOW);
    expect(lines(card.blocks[0]).Stop).toEqual(['1,446.05', 'moved to cost (the entry price) from 1,160.00 at 10:17']);
  });
});
