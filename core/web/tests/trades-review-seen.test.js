// Owner 2 Nov 2026: Trades showed REVIEW READY on every closed trade after each reload because the opened rows were kept
// only in page memory. The opened rows of the IST day are kept in the viewer's storage (viewer-prefs readSeen/writeSeen).
import {describe, expect, it} from 'vitest';
import {readSeen, writeSeen, SEEN_KEY} from '../lib/ui-core/viewer-prefs.js';

const store = () => { const m = new Map(); return {getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), m}; };

describe('trades opened today survive a reload', () => {
  it('a row opened today stays opened after a reload the same day', () => {
    const s = store();
    writeSeen(s, 'trades-review', '2026-11-02', new Set(['leg-1', 'leg-2']));
    expect([...readSeen(s, 'trades-review', '2026-11-02')]).toEqual(['leg-1', 'leg-2']);
  });
  it('another day starts with nothing opened; blocked storage reads as nothing', () => {
    const s = store();
    writeSeen(s, 'trades-review', '2026-11-02', new Set(['leg-1']));
    expect(readSeen(s, 'trades-review', '2026-11-03').size).toBe(0);
    expect(readSeen(null, 'trades-review', '2026-11-02').size).toBe(0);
    expect(writeSeen({setItem: () => { throw new Error('full'); }, getItem: () => null}, 'x', 'd', new Set(['a']))).toBe(false);
    expect(s.m.has(SEEN_KEY)).toBe(true);
  });
});
