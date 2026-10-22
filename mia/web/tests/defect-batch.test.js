// T-292 client-side defects (docs/reviews/2026-10/13-defect-batch.md)
import { describe, expect, it } from 'vitest';
import { istStamp } from '../lib/ist-format';
import { eventLabel, eventName, DASH } from '../lib/personal-trades';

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
    expect(eventName('PERSONAL_OPENED')).toBe('Personal opened');
    expect(eventLabel({ type: 'TRAIL_MOVED' })).toBe('Trail moved');
    // T-913: the Tracker's retired flag (alerts.yaml retired.events) decides, never a client list
    expect(eventLabel({ type: 'LIMIT_LOSS_EXIT', retired: true })).toBe('Limit loss exit (retired rule)');
    expect(eventLabel({})).toBe(DASH);
  });
});
