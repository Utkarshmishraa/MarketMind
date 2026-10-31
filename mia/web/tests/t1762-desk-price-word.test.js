import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const {trackerPriceWord} = require('../lib/position-price-word.js');   // T-2507 audit M8: the one price word
const rows = require('../lib/desk-logic/desk-rows.js');

describe('Desk position price word', () => {
  it('ages a last live answer with the shared Tracker rule', () => {
    const now = Date.parse('2026-10-24T04:00:00Z');
    const old = {price_state: 'live', price_at: '2026-10-24T03:59:54Z'};
    const fresh = {price_state: 'live', price_at: '2026-10-24T03:59:58Z'};
    expect(trackerPriceWord(old, now)).toBe('last trade');
    expect(rows.positionPriceAge(old, now)).toBe('6 s old');
    expect(trackerPriceWord(fresh, now)).toBe('live');
    expect(rows.positionPriceAge(fresh, now)).toBe('');
  });

  it('T-1966 separates the stale-trade age from the live word at the Desk row threshold', () => {
    const now = Date.parse('2026-10-23T11:30:00+05:30');
    const trackerRow = ageSeconds => ({price_state: 'live', price_at: new Date(now - ageSeconds * 1000).toISOString(),
      price_answered_at: now - ageSeconds * 1000, ltp: 110});
    const old = trackerRow(8), fresh = trackerRow(4);
    expect(trackerPriceWord(old, now)).toBe('last trade');
    expect(rows.positionPriceAge(old, now)).toBe('8 s old');
    expect(trackerPriceWord(fresh, now)).toBe('live');
    expect(rows.positionPriceAge(fresh, now)).toBe('');
  });
});
