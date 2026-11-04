// R11-32 (T-2727): the alert sounds' day filter takes its IST day key from the shared IST format, not its own
// toLocaleDateString; the key flips at IST midnight, and an unreadable instant gives '' (the day filter is skipped).
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import fx from '../lib/desk-logic/alerts-fx.js';

describe('R11-32 alerts-fx IST day from the shared format', () => {
  it('the IST day key flips at IST midnight, not UTC midnight', () => {
    expect(fx.istDayOf(Date.parse('2026-10-16T18:29:59Z'))).toBe('2026-10-16');
    expect(fx.istDayOf(Date.parse('2026-10-16T18:30:00Z'))).toBe('2026-10-17');
    expect(fx.istDayOf(NaN)).toBe('');
  });
  it('alerts-fx.js has no own toLocaleDateString', () => {
    const src = fs.readFileSync(fileURLToPath(new URL('../lib/desk-logic/alerts-fx.js', import.meta.url)), 'utf8');
    expect(src).not.toMatch(/toLocaleDateString\s*\(/);
  });
});
