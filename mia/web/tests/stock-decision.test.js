import { describe, expect, it } from 'vitest';

import {
  resolveEntryMetric,
  resolveInvestmentView,
  resolvePortfolioAction,
} from '../lib/stock-decision.js';

const fmtPrice = (value) => `₹${Number(value).toFixed(2)}`;

describe('stock decision display helpers', () => {
  it('shows the server wording for a not-held recommendation', () => {
    expect(resolveInvestmentView({ recommendation: 'HOLD', recommendationLabel: 'STRONG SETUP, ENTRY NOT REACHED' }, false)).toBe('STRONG SETUP, ENTRY NOT REACHED');
  });

  it('maps not-held hold recommendations into a pullback action when a preferred zone exists', () => {
    const result = resolvePortfolioAction({
      positionDecision: {
        recommendation: 'HOLD',
        recommendationLabel: 'HOLD',
        addMoreZone: { low: 7152.89, high: 7334.44 },
      },
      technicalSignal: 'BUY',
      plan: {
        aggressiveEntry: { low: 7588, high: 7689 },
      },
      hasActivePosition: false,
      formatPrice: fmtPrice,
    });

    expect(result.label).toBe('ENTRY ZONE LOWER');
    expect(result.note).toContain('₹7152.89 – ₹7334.44');
  });

  it('distinguishes setup entry from preferred pullback when both zones exist', () => {
    expect(resolveEntryMetric({
      hasActivePosition: false,
      positionDecision: {
        addMoreZone: { low: 7152.89, high: 7334.44 },
      },
      plan: {
        aggressiveEntry: { low: 7588, high: 7689 },
      },
      formatPrice: fmtPrice,
    })).toEqual({
      label: 'Setup entry',
      value: '₹7588.00 – ₹7689.00',
    });
  });

  it('preserves held-position actions without remapping them to watchlist language', () => {
    expect(resolvePortfolioAction({
      positionDecision: {
        recommendation: 'HOLD',
        recommendationLabel: 'HOLD',
        suggestedAction: 'Wait — no action needed',
      },
      technicalSignal: 'BUY',
      plan: {},
      hasActivePosition: true,
      formatPrice: fmtPrice,
    })).toEqual({
      label: 'HOLD',
      note: 'Wait — no action needed',
    });
  });
});
