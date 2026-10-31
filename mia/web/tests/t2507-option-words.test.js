// T-2507 (design 8.3): the plain words for what option positions at a strike are doing come from ONE place,
// lib/option-context.js, so the Options page's near-price signals and the Desk's strike line say the same thing.
// Fails on the old code: option-context.js had no positionWords / strikeSignalText (the page said "long build-up").
import {describe, expect, it} from 'vitest';
import {positionWords, strikeSignalText} from '../lib/option-context.js';

describe('T-2507 option position words', () => {
  it('names each build-up class per leg in plain words', () => {
    expect(positionWords('CE', 'SHORT_BUILDUP')).toBe('Calls being written');
    expect(positionWords('PE', 'LONG_BUILDUP')).toBe('Puts being bought');
    expect(positionWords('ce', 'long_buildup')).toBe('Calls being bought');
    expect(positionWords('PE', 'SHORT_BUILDUP')).toBe('Puts being written');
    expect(positionWords('CE', 'SHORT_COVERING')).toBe('Calls being bought back');
    expect(positionWords('PE', 'LONG_UNWINDING')).toBe('Puts being sold off');
    // OI never shows who holds a contract (T-898 M6a): no "writer" or "buyer" on a face
    for (const leg of ['CE', 'PE']) for (const cls of ['LONG_BUILDUP', 'SHORT_BUILDUP', 'SHORT_COVERING', 'LONG_UNWINDING'])
      expect(positionWords(leg, cls)).not.toMatch(/writer|buyer/i);
  });
  it('never guesses: an unknown leg or class has no words', () => {
    expect(positionWords('FUT', 'LONG_BUILDUP')).toBeNull();
    expect(positionWords('CE', null)).toBeNull();
    expect(positionWords('CE', 'UNCLASSIFIED')).toBeNull();
  });
  it('places the words at a strike', () => {
    expect(strikeSignalText('CE', 'SHORT_BUILDUP', 24500)).toBe('Calls being written at 24,500');
    expect(strikeSignalText('PE', 'LONG_BUILDUP', null)).toBe('Puts being bought');
    expect(strikeSignalText('PE', null, 24500)).toBeNull();
  });
});
