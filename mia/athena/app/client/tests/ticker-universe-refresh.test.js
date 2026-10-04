import { describe, expect, it } from 'vitest';

import {
  evaluateTickerUniverseRefresh,
  snapshotTickerUniverse,
} from '../lib/ticker-universe-refresh.js';

const rows = [{
  symbol: 'INFY',
  lastSignal: 'BUY',
  lastConfidence: 0.82,
  lastAnalyzedAt: '2026-08-01T10:00:00+00:00',
  isPendingRescan: true,
}];

describe('ticker universe refresh state', () => {
  it('restores rows on a foreground reset even when the response is unchanged', () => {
    const previousSnapshot = snapshotTickerUniverse(rows, 1);

    const result = evaluateTickerUniverseRefresh({
      items: rows,
      total: 1,
      previousSnapshot,
      reset: true,
    });

    expect(result.shouldApply).toBe(true);
  });

  it('deduplicates an unchanged background refresh', () => {
    const previousSnapshot = snapshotTickerUniverse(rows, 1);

    const result = evaluateTickerUniverseRefresh({
      items: rows,
      total: 1,
      previousSnapshot,
      reset: false,
    });

    expect(result.shouldApply).toBe(false);
  });
});
