import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const desk = require('../lib/desk-logic/desk-model.js');

describe('Desk position price word', () => {
  it('ages a last live answer with the shared Tracker rule', () => {
    const now = Date.parse('2026-10-24T04:00:00Z');
    expect(desk.positionPriceWord({price_state: 'live', price_at: '2026-10-24T03:59:54Z'}, now)).toBe('last trade');
    expect(desk.positionPriceWord({price_state: 'live', price_at: '2026-10-24T03:59:58Z'}, now)).toBe('live');
  });
});
