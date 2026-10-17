import {describe, expect, it} from 'vitest';
import {ageLabel} from '../lib/ist-format';

describe('T-959 client age wording', () => {
  it.each([
    [45, '45 s'],
    [100, '2 min'],
    [7000, '1 h 57 min'],
    [90000, '16 Oct'],
  ])('formats %i seconds consistently', (seconds, expected) => {
    expect(ageLabel(seconds, Date.parse('2026-10-17T12:00:00Z'))).toBe(expected);
  });
});