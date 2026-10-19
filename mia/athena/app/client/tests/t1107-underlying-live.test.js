import {describe, expect, it} from 'vitest';
import {tickFor, withLiveCandle} from '../components/chart-v2/IdeaComparisonPanel.jsx';

// T-1107 (live 19 Oct 10:52): the underlying pane under an option chart ignored the live stream.
describe('underlying pane live ticks', () => {
  const now = Date.parse('2026-10-19T10:52:00+05:30');
  const packet = {source: 'KITE_WEBSOCKET', ws: {connected: true}, prices: [
    {symbol: 'NIFTY', exchange: 'NSE', ltp: 23051.85, priceAt: '2026-10-19T05:22:00+00:00', ageSeconds: 0.2},
    {symbol: 'BANKNIFTY', exchange: 'NSE', ltp: 55400, ageSeconds: 0.2}]};
  it('takes only this symbol and only a fresh, connected price', () => {
    expect(tickFor(packet, 'NIFTY', 'NSE', 120, now)).toMatchObject({ltp: 23051.85, at: Math.floor(Date.parse('2026-10-19T05:22:00Z') / 1000)});
    expect(tickFor(packet, 'FINNIFTY', 'NSE', 120, now)).toBeNull();
    expect(tickFor({...packet, ws: {connected: false}}, 'NIFTY')).toBeNull();
    expect(tickFor({...packet, prices: [{...packet.prices[0], ageSeconds: 500}]}, 'NIFTY')).toBeNull();
  });
  it('puts the forming bar on top of the closed history', () => {
    const closed = [{time: 100, open: 1, high: 2, low: 1, close: 2, volume: 5}, {time: 400, open: 2, high: 3, low: 2, close: 3, volume: 6}];
    expect(withLiveCandle(closed, null)).toBe(closed);
    expect(withLiveCandle(closed, {time: 700, open: 3, high: 4, low: 3, close: 4}).at(-1)).toMatchObject({time: 700, close: 4});
    const same = withLiveCandle(closed, {time: 400, open: 2, high: 3.5, low: 2, close: 3.4});
    expect(same).toHaveLength(2); expect(same.at(-1)).toMatchObject({time: 400, close: 3.4, volume: 6});
    expect(withLiveCandle(closed, {time: 100, open: 1, high: 1, low: 1, close: 1})).toBe(closed);   // older than history
  });
});
