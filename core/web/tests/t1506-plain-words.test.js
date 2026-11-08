import {describe, expect, it} from 'vitest';
import {plainBasis, withoutIds} from '../lib/plain-basis.js';
import {NOT_AVAILABLE, withoutUnavailable} from '../components/dashboard/model.js';

// T-1506: the Trades and Dashboard words for a missing figure, and the Tracker's own texts (raw status words, decision
// and ticket ids) said plainly; the raw text stays in the tooltip (title). Fails on the old build: unavailableText read
// "UNAVAILABLE: ... (backend ticket T-391.BE4)", the rule check showed "UNAVAILABLE", and a Tracker note "(D-001)".
describe('T-1506 plain words for missing figures and Tracker texts', () => {
  it('the Tracker texts drop decision and ticket ids and say status words plainly, raw text in the title', () => {
    const note = 'NRML: not auto squared off by Zerodha; an open position carries overnight (D-001)';
    expect(plainBasis(note)).toEqual({text: 'NRML: not auto squared off by Zerodha; an open position carries overnight', title: note});
    expect(plainBasis('UNKNOWN: no stop set')).toEqual({text: 'Not known: no stop set', title: 'UNKNOWN: no stop set'});
    expect(plainBasis('stop moved after entry, ADVISORY rules (D-006, T-400) UNAVAILABLE').text).toBe('stop moved after entry, ADVISORY rules not available');
    expect(withoutIds('Tracker R basis; T-400')).toBe('Tracker R basis');
    expect(withoutIds('T-391.BE4: not recorded')).toBe('not recorded');
    expect(plainBasis('NIFTY 25200 CE · P&L · STALE')).toEqual({text: 'NIFTY 25200 CE · P&L · STALE', title: undefined});
  });
});
