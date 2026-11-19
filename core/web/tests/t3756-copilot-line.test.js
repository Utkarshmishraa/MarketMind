// T-3756 slice (position co-pilot, first slice): the open row's Co-pilot line says the room to the stop and to the next target,
// the underlying points the delta turns it into, and what time costs an hour, from the service's `copilot` block; modelled
// figures are marked and nothing reads as an order. Fails on the old code: no such line. Fixed SIMULATED block, no network.
import {describe, expect, it} from 'vitest';
import {copilotLine} from '../components/trades/trades-extras.js';

const BLOCK = {state: 'ok', information_only: true, quality: 'LIVE', label: 'advice only, never an order',
  distance: {to_stop: {premium: 90, pct: 13.8, underlying_points: 187.4}, to_target: {premium: 150, pct: 23.1, underlying_points: 312.9},
    points_basis: 'about: the option delta now (MODELLED)'},
  decay: {per_day_rupees: -426.78, per_hour_rupees: -66.51, basis: 'MODELLED: one calendar day theta over the session'}, reasons: []};

describe('T-3756 the Co-pilot line of an open position', () => {
  it('says room to the stop and the target with underlying points and the hourly cost of time', () => {
    const line = copilotLine({underlying: 'BANKNIFTY', copilot: BLOCK});
    expect(line.text).toBe('To stop 90.00 (13.8%), about 187 points on Bank NIFTY · to target 150.00 (23.1%), about 313 points on Bank NIFTY · time costs about ₹67 an hour (modelled)');
    expect(line.tone).toBe('info');
    expect(line.help).toMatch(/never an order/);
    expect(line.text).not.toMatch(/\b(buy|sell|exit now|book)\b/i);
  });
  it('T-3776: says when the position is the same bet as another of yours, alone or after the figures', () => {
    expect(copilotLine({copilot: {...BLOCK, distance: null, decay: null, same_bet: 'Same bet as your Bank NIFTY call'}}).text).toBe('Same bet as your Bank NIFTY call');
    expect(copilotLine({underlying: 'BANKNIFTY', copilot: {...BLOCK, same_bet: 'Same bet as your Bank NIFTY call'}}).text).toMatch(/an hour \(modelled\) · Same bet as your Bank NIFTY call$/);
  });
  it('a sold option says time pays, a stale price is amber, and a missing figure is simply left out', () => {
    const sold = copilotLine({copilot: {...BLOCK, quality: 'STALE', distance: {to_stop: null, to_target: null}, decay: {per_hour_rupees: 30}}});
    expect(sold.text).toBe('time pays about ₹30 an hour (modelled)');
    expect(sold.tone).toBe('act');
    const noPoints = copilotLine({copilot: {...BLOCK, distance: {to_stop: {premium: 10, pct: 2, underlying_points: null}}, decay: null}});
    expect(noPoints.text).toBe('To stop 10.00 (2.0%)');
  });
  it('shows nothing when the block is missing, unavailable or empty', () => {
    expect(copilotLine({})).toBeNull();
    expect(copilotLine({copilot: null})).toBeNull();
    expect(copilotLine({copilot: {state: 'unavailable'}})).toBeNull();
    expect(copilotLine({copilot: {...BLOCK, distance: {to_stop: null, to_target: null}, decay: null}})).toBeNull();
    expect(copilotLine({copilot: {...BLOCK, distance: {to_stop: {premium: -5}}, decay: null}})).toBeNull();   // past the stop: the row's own word says it
  });
});
