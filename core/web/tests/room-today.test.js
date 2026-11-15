// Committee review 13 Nov 2026: lib/room-today.js words the server's Room today. Action 6: with two Kite accounts it names
// the account it covers (the risk-day `scope`). Action 2: an open risk the server could not total is "at least" its
// measured legs, the unmeasured ones named, never blank. Mocked risk-day bodies; no clock (the session is passed in).
import {describe, expect, it} from 'vitest';
import {roomToday} from '../lib/room-today.js';

const body = {realised_net: -2000, open_risk: 30000, room_today: {state: 'OK', limit: 50000, used: 32000, left: 18000, losses_in_a_row: 1}};

describe('roomToday', () => {
  it('names the account it covers when the server says whose it is', () => {
    const v = roomToday({...body, scope: {id: 'second', letter: 'b', label: 'Account B (main)', role: 'book'}}, {session: 'OPEN'});
    expect(v.account).toBe('Account B (main)');
    expect(v.change.startsWith('Account B (main) · ')).toBe(true);
    expect(roomToday(body, {session: 'OPEN'}).account).toBe(null);
  });
  it('says at least the measured open risk and names the legs it could not measure', () => {
    const v = roomToday({...body, open_risk: null, open_risk_at_least: 34280, open_risk_unknown: ['SENSEX 82600 CE']}, {session: 'OPEN'});
    expect(v.change).toMatch(/at least ₹34,280 at risk if the stops are hit \(not counted: SENSEX 82600 CE\)/);
  });
  it('T-3357: an unknown worst case keeps the known open risk and realised loss beside its reason', () => {
    // futures legs open: the open risk is known, the worst case is not (one leg's today figure unknown)
    const unknown = {state: 'UNKNOWN', limit: 50000, used: null, left: null, losses_in_a_row: 1,
      reason: 'today’s P&L unknown on NIFTY JAN FUT: carry price unknown'};
    const v = roomToday({...body, open_risk: 71472, room_today: unknown}, {session: 'OPEN'});
    expect(v.reason).toBe('Not known: today’s P&L unknown on NIFTY JAN FUT: carry price unknown');
    expect(v.value).toBe(null);
    expect(v.left).toBe(null);
    expect(v.change).toMatch(/₹71,472 at risk if the stop is hit/);
    expect(v.change).toMatch(/₹2,000 lost today/);
    // a real unknown stays unknown: no open risk figure is made up when the server has none
    const none = roomToday({...body, realised_net: null, open_risk: null, room_today: unknown}, {session: 'OPEN'});
    expect(none.change).not.toMatch(/at risk|lost today|₹0/);
  });
});
