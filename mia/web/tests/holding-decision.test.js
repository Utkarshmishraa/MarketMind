import { describe, expect, it } from 'vitest';

import {
  holdingDecisionMissingLayers,
  holdingDecisionReadiness,
  holdingDecisionTone,
} from '../lib/holding-decision.js';

describe('holding decision presentation', () => {
  it('uses explicit evidence readiness without treating it as confidence', () => {
    expect(holdingDecisionReadiness({ investmentReadiness: { value: 29 } })).toBe(29);
  });

  it('derives readiness from coverage for backward-compatible payloads', () => {
    expect(holdingDecisionReadiness({
      evidenceCoverage: [{ completion: 100 }, { completion: 50 }, { completion: 0 }],
    })).toBe(50);
  });

  it('assigns risk-oriented tones to position actions', () => {
    expect(holdingDecisionTone('EXIT')).toBe('var(--down)');   // T-1070: house colours
    expect(holdingDecisionTone('ADD_ON_DIPS')).toBe('var(--up)');
    expect(holdingDecisionTone('HOLD')).toBe('var(--info)');
  });

  it('lists only incomplete evidence layers', () => {
    expect(holdingDecisionMissingLayers({
      evidenceCoverage: [
        { layer: 'Technical', completion: 100 },
        { layer: 'Fundamentals', completion: 50 },
        { layer: 'News', completion: 0 },
      ],
    })).toEqual(['Fundamentals', 'News']);
  });
});
