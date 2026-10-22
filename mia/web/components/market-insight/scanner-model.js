const reported = value => value == null || value === '' ? 'Not supplied by this source' : value;

/** Combines the scanner response with the exact Dashboard mover mapper; this only formats supplied fields. */
export function scannerHomeRows(data, movers, formatMove = value => String(value)) {
  const scanner = ['rising', 'falling'].flatMap(direction => (data?.[direction] || []).map(row => ({
    key: `scanner:${direction}:${row.symbol}`,
    source: 'Scanner',
    direction: direction === 'rising' ? 'Rising' : 'Falling',
    symbol: row.symbol || 'Symbol not supplied',
    ltp: reported(row.ltp),
    change: row.change_pct == null ? 'Not supplied by scanner' : formatMove(row.change_pct),
    gap: reported(row.gap_pct),
    pdh: reported(row.pdh),
    pdl: reported(row.pdl),
    tag: reported(row.tag || row.tags?.join(', ')),
    relVolume: reported(row.rel_volume),
  })));
  const dashboard = ['rising', 'falling'].flatMap(direction => (movers?.[direction] || []).map(row => ({
    key: `dashboard:${direction}:${row.symbol}`,
    source: 'Dashboard',
    direction: direction === 'rising' ? 'Rising' : 'Falling',
    symbol: row.symbol || 'Symbol not supplied',
    ltp: reported(row.currentPrice),
    change: row.move == null ? 'Not supplied by Dashboard quotes' : formatMove(row.move),
    gap: 'Not supplied by Dashboard quotes',
    pdh: 'Not supplied by Dashboard quotes',
    pdl: 'Not supplied by Dashboard quotes',
    tag: 'Not supplied by Dashboard quotes',
    relVolume: 'Not supplied by Dashboard quotes',
  })));
  return [...scanner, ...dashboard];
}

export function scannerIndicatorRows(data) {
  const rows = [
    ['Close', 'close'], ['EMA 9', 'ema9'], ['EMA 21', 'ema21'], ['EMA 44', 'ema44'],
    ['EMA 200', 'ema200'], ['RSI 14', 'rsi14'], ['ATR 14', 'atr14'], ['VWAP (session)', 'vwap'],
  ];
  return rows.map(([indicator, key]) => ({
    indicator,
    ...Object.fromEntries(['5m', '15m', '60m'].map(tf => [tf, data?.tf?.[tf]?.[key] ?? 'Not reported by scanner'])),
  }));
}

export function scannerDetailFacts(data) {
  const price = data?.price || {};
  return [
    ['LTP', price.ltp], ['PDC', price.pdc], ['PDH', price.pdh], ['PDL', price.pdl],
    ['% change', price.change_pct], ['Gap', price.gap_pct],
  ].map(([label, value]) => ({label, value: value == null ? 'Not reported by scanner' : String(value)}));
}

export function scannerRuleRows(data) {
  return ['ce', 'pe'].map(side => {
    const rule = data?.rules?.[side] || {};
    return {
      side: side.toUpperCase(),
      state: rule.state || 'Not reported by scanner',
      conditions: Array.isArray(rule.conditions) ? rule.conditions.map(item => `${item.label || item.id || 'Condition'}: ${item.ok === true ? 'met' : item.ok === false ? 'not met' : 'unknown'}${item.value == null ? '' : `; value ${item.value}`}${item.threshold == null ? '' : `; threshold ${item.threshold}`}`).join(' · ') : 'Conditions not reported by scanner',
    };
  });
}
