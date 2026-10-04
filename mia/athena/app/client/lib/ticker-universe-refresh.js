export function snapshotTickerUniverse(items = [], total = 0) {
  const payload = items.map((item) => [
    item.symbol || '',
    item.lastSignal || '',
    Number(item.lastConfidence || 0).toFixed(4),
    item.lastEventAt || '',
    item.lastAnalyzedAt || '',
    item.inWatchlist ? 1 : 0,
    item.isTracked ? 1 : 0,
    item.isPendingRescan ? 1 : 0,
  ]);
  return JSON.stringify([total, payload]);
}

export function evaluateTickerUniverseRefresh({
  items = [],
  total = 0,
  previousSnapshot = '',
  reset = false,
} = {}) {
  const snapshot = snapshotTickerUniverse(items, total);
  return {
    snapshot,
    shouldApply: reset || snapshot !== previousSnapshot,
  };
}
