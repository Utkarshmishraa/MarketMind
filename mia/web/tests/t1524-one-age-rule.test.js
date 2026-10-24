// T-1524: one age rule for web and Desk. The web's ageChip (lib/ui-core/age.js) floors to whole minutes; the Desk wrote
// "STALE · N min" by hand with Math.round (89 s read "2 min" on the Desk and "1 min" on the web) and kept its own copy
// of the quote stale limit (QUOTE_BUDGET_S = 60). Old code: the Desk said 2 min / 3 min here, and a 90 s old quote showed
// STALE although the monitor's own limit was 120 s.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {ageChip} from '../lib/ui-core/age.js';

const require = createRequire(import.meta.url);
const F = require('../lib/desk-logic/desk-format.js');
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-26T05:00:00Z');   // 10:30 IST, fixed clock

describe('one age rule (web ageChip = Desk)', () => {
  it.each([61, 89, 150, 179, 1799, 3599, 7300])('a stale value %i s old reads the same minutes on web and Desk', (s) => {
    const web = ageChip({asOf: NOW - s * 1000, now: NOW, staleAfterS: 30}).chip;
    expect(F.staleAge(s)).toBe(web);
  });

  it('the Desk age label floors whole minutes like the web', () => {
    expect(F.ageLabel(89, NOW)).toBe('1 min');
    expect(F.ageLabel(179, NOW)).toBe('2 min');
    expect(F.ageLabel(3599, NOW)).toBe('59 min');
    expect(F.ageLabel(7170, NOW)).toBe('1 h 59 min');
  });

  it("a quote's age shows only past the monitor answer's own limit, never a Desk copy of it", () => {
    const item = {quote_display: {state: 'LIVE', ltp: 101.5, as_of: new Date(NOW - 90_000).toISOString()}};
    expect(M.premiumFacts(item, NOW, 120).showAge).toBe(false);   // 90 s, limit 120 s: fresh, no age
    expect(M.premiumFacts(item, NOW, 60).showAge).toBe(true);
    expect(M.premiumFacts(item, NOW, null).showAge).toBe(false);  // limit unknown: only the server's STALE shows an age
    expect('QUOTE_BUDGET_S' in M).toBe(false);
  });
});
