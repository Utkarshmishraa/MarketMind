import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const desk = require('../lib/desk-logic/desk-model.js');
const rows = require('../lib/desk-logic/desk-rows.js');

describe('Desk position price word', () => {
  it('ages a last live answer with the shared Tracker rule', () => {
    const now = Date.parse('2026-10-24T04:00:00Z');
    const old = {price_state: 'live', price_at: '2026-10-24T03:59:54Z'};
    const fresh = {price_state: 'live', price_at: '2026-10-24T03:59:58Z'};
    expect(desk.positionPriceWord(old, now)).toBe('last trade');
    expect(rows.positionPriceAge(old, now)).toBe('6 s old');
    expect(desk.positionPriceWord(fresh, now)).toBe('live');
    expect(rows.positionPriceAge(fresh, now)).toBe('');
  });
});
