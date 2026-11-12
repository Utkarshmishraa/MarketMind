// T-3391 (owner 12 Nov 2026): one Kite account is the main book, another is tracked. The Trades totals are the book's
// alone, named; the tracked account has its own tile, labelled tracked; nothing adds the two. One account: as before.
// Fixture values only; no network.
import { describe, expect, it } from 'vitest';

import { totalsKpis } from '../lib/trade-totals.js';

describe('T-3391 Trades totals by role', () => {
  const totals = { today: { net: 300, open: 100, word: 'live', is_today: true }, week: { net: 900, trades: 2 } };
  it('one account: the tiles are as before', () => {
    expect(totalsKpis(totals).map(t => t.label)).toEqual(['Net today', 'Open P&L', 'Net this week']);
  });
  it('a tracked account: the headline is the book, named, and the tracked net is its own tile, never added', () => {
    const two = { ...totals, today: { ...totals.today, scope: 'Mother', tracked: [{ label: 'Owner', net: 200, word: 'live' }] } };
    const tiles = totalsKpis(two);
    expect(tiles.map(t => t.label)).toEqual(['Net today · Mother', 'Net today · Owner (tracked)',
      'Open P&L · Mother', 'Net this week · Mother']);
    expect(tiles.map(t => t.numeric)).toEqual([300, 200, 100, 900]);   // the book's 300 is not 500 (no mixed total)
    expect(tiles.some(t => /All accounts/.test(t.label))).toBe(false);
  });
});
