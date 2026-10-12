const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const number = value => typeof value === 'number' && Number.isFinite(value) ? value : 0;
const text = value => typeof value === 'string' ? value : null;

export function offlineDataRequestDto(request) {
  const headers = new Headers();
  for (const name of ['x-request-id', 'x-correlation-id', 'x-client-page', 'x-client-action']) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  return { headers, requestId: headers.get('x-request-id') || '-' };
}

export function offlineDataFallbackDto() {
  return {
    symbols: [], totalSymbols: 0,
    instruments: { NSE: 0, BSE: 0, NSEfresh: false, BSEfresh: false },
    generatedAt: null, offline: true,
  };
}

export function offlineDataResponseDto(value) {
  if (!isRecord(value) || !Array.isArray(value.symbols)) throw new TypeError('Invalid offline data status');
  const instruments = isRecord(value.instruments) ? value.instruments : {};
  const symbols = value.symbols.map((entry) => isRecord(entry) ? ({
    symbol: text(entry.symbol),
    bars: number(entry.bars),
    firstDate: text(entry.firstDate),
    lastDate: text(entry.lastDate),
    updatedAt: text(entry.updatedAt),
  }) : null).filter(Boolean);
  return {
    symbols,
    totalSymbols: number(value.totalSymbols),
    isins: number(value.isins),
    instruments: {
      NSE: number(instruments.NSE),
      BSE: number(instruments.BSE),
      NSEfresh: instruments.NSEfresh === true,
      BSEfresh: instruments.BSEfresh === true,
    },
    generatedAt: text(value.generatedAt),
    ...(value.offline === true ? { offline: true } : {}),
  };
}
