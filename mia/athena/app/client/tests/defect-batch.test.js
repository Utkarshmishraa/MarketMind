// T-292 client-side defects (docs/reviews/2026-10/13-defect-batch.md)
import { describe, expect, it } from 'vitest';
import { aiadBaseFor, aiadKnowledgeUrl } from '../lib/aiad';
import { istStamp } from '../lib/ist-format';
import { eventLabel, eventName, DASH } from '../lib/personal-trades';

describe('FT-31 AIAD link follows the visitor host', () => {
  it('uses loopback for loopback hosts and the LAN name for a phone', () => {
    expect(aiadBaseFor('localhost:3000', '')).toBe('http://127.0.0.1:3100');
    expect(aiadBaseFor('127.0.0.1:3000', '')).toBe('http://127.0.0.1:3100');
    expect(aiadBaseFor('', '')).toBe('http://127.0.0.1:3100');
    expect(aiadBaseFor('192.168.1.20:3000', '')).toBe('http://192.168.1.20:3100');
    expect(aiadBaseFor('mia-box.local:3000', '')).toBe('http://mia-box.local:3100');
  });
  it('an explicit URL always wins; hostile host headers fall back to loopback', () => {
    expect(aiadBaseFor('192.168.1.20:3000', 'https://aiad.example/')).toBe('https://aiad.example');
    expect(aiadBaseFor('evil.com/x?y', '')).toBe('http://127.0.0.1:3100');
  });
  it('builds the knowledge URL on the given base', () => {
    expect(aiadKnowledgeUrl('nifty', 'http://192.168.1.20:3100')).toBe('http://192.168.1.20:3100/?tab=knowledge&symbol=NIFTY');
  });
});

describe('FT-32 one IST stamp', () => {
  it('prints date, 12-hour time and the zone; empty for invalid values', () => {
    expect(istStamp('2026-10-05T12:20:35Z')).toBe('5 Oct 2026, 05:50 pm IST');
    expect(istStamp('2026-10-05T12:20:35Z', true)).toBe('5 Oct 2026, 05:50:35 pm IST');
    expect(istStamp(new Date('2026-10-05T12:20:00Z'))).toBe('5 Oct 2026, 05:50 pm IST');
    expect(istStamp('')).toBe('');
    expect(istStamp('nonsense')).toBe('');
  });
});

describe('FT-40 event labels are words', () => {
  it('humanises enum names', () => {
    expect(eventName('PERSONAL_OPENED')).toBe('Personal opened');
    expect(eventLabel({ type: 'TRAIL_MOVED' })).toBe('Trail moved');
    expect(eventLabel({ type: 'LIMIT_LOSS_EXIT' })).toBe('Limit loss exit (retired rule)');
    expect(eventLabel({})).toBe(DASH);
  });
});
