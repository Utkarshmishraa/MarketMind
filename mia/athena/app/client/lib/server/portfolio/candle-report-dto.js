const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const finite = value => typeof value === 'number' && Number.isFinite(value) ? value : 0;
const text = value => typeof value === 'string' ? value : null;

export function candleReportRequestDto(request) {
  const headers = new Headers();
  for (const name of ['x-request-id', 'x-correlation-id', 'x-client-page', 'x-client-action']) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  return { headers, requestId: headers.get('x-request-id') || '-' };
}

export function candleReportFallbackDto() {
  return { symbols: [], totalSymbols: 0, totalSizeBytes: 0, offline: true };
}

export function candleReportResponseDto(value) {
  if (!isRecord(value) || !Array.isArray(value.symbols)) throw new TypeError('Invalid candle report');
  const symbols = value.symbols.map((entry) => {
    if (!isRecord(entry)) return null;
    return {
      symbol: text(entry.symbol),
      bars: finite(entry.bars),
      firstDate: text(entry.firstDate),
      lastDate: text(entry.lastDate),
      staleDays: finite(entry.staleDays),
    };
  }).filter(Boolean);
  return {
    generatedAt: text(value.generatedAt),
    totalSymbols: finite(value.totalSymbols),
    totalSizeBytes: finite(value.totalSizeBytes),
    noDataSymbols: finite(value.noDataSymbols),
    sampleSize: Number.isInteger(value.sampleSize) ? value.sampleSize : symbols.length,
    symbols,
    ...(value.offline === true ? { offline: true } : {}),
  };
}
