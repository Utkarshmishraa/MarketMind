// T-292 client-side defects (docs/reviews/2026-10/13-defect-batch.md)
import { describe, expect, it } from 'vitest';
import { istStamp } from '../lib/ist-format';
import { eventName, DASH } from '../lib/personal-trades';

describe('FT-32 one IST stamp', () => {
  it('prints date, 24-hour time and the zone (A-12); empty for invalid values', () => {
    expect(istStamp('2026-10-05T12:20:35Z')).toBe('5 Oct 2026, 17:50 IST');
    expect(istStamp('2026-10-05T12:20:35Z', true)).toBe('5 Oct 2026, 17:50:35 IST');
    expect(istStamp(new Date('2026-10-05T12:20:00Z'))).toBe('5 Oct 2026, 17:50 IST');
    expect(istStamp('')).toBe('');
    expect(istStamp('nonsense')).toBe('');
  });
});

describe('FT-40 event labels are words', () => {
  it('humanises enum names', () => {
    expect(eventName('PERSONAL_OPENED')).toBe('Position opened');   // T-4170: plain words, not the service's code word
    expect(eventName('TRAIL_MOVED')).toBe('Stop trailed');
    expect(eventName(undefined)).toBe(DASH);
  });
});
