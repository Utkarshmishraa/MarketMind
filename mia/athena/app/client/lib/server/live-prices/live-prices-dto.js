const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const safeText = value => typeof value === 'string' ? value.replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, 200) : null;
const safeNumber = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
const safeBoolean = value => typeof value === 'boolean' ? value : null;

const PRICE_FIELDS = {
  symbol: safeText,
  exchange: safeText,
  ltp: safeNumber,
  snapshotLtp: safeNumber,
  ltpDiffPct: safeNumber,
  open: safeNumber,
  high: safeNumber,
  low: safeNumber,
  close: safeNumber,
  volume: safeNumber,
  ohlcFresh: safeBoolean,
  isSnapshot: safeBoolean,
  isHistorical: safeBoolean,
  netChange: safeNumber,
  changePercent: safeNumber,
};

function priceDto(value) {
  if (!isRecord(value)) return null;
  const result = {};
  for (const [key, parse] of Object.entries(PRICE_FIELDS)) {
    if (Object.hasOwn(value, key)) result[key] = parse(value[key]);
  }
  return result;
}

export function livePricesErrorDto(value) {
  if (!isRecord(value)) return {};
  return ['detail', 'error'].some(key => typeof value[key] === 'string')
    ? { error: 'Live prices are temporarily unavailable.' }
    : {};
}

export function livePricesResponseDto(value) {
  if (!isRecord(value)) throw new TypeError('Invalid live prices response');
  if (!Array.isArray(value.prices)) {
    const errors = livePricesErrorDto(value);
    if (Object.keys(errors).length) return errors;
    throw new TypeError('Invalid live prices response');
  }

  const source = ['kite_api', 'none', 'historical', 'offline', 'snapshot'].includes(value.source) ? value.source : 'none';
  const dataMode = ['live', 'historical', 'offline'].includes(value.dataMode) ? value.dataMode : null;
  const fetchedAt = safeText(value.fetchedAt);
  return {
    source,
    ...(dataMode ? { dataMode } : {}),
    ...(typeof value.marketOpen === 'boolean' ? { marketOpen: value.marketOpen } : {}),
    ...(fetchedAt ? { fetchedAt } : {}),
    prices: value.prices.map(priceDto).filter(Boolean),
    errors: Array.isArray(value.errors) ? value.errors.map(safeText).filter(Boolean) : [],
  };
}
