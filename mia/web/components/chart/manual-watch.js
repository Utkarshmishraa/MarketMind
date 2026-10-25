const MAX_WATCHED_CHARTS = 12;
const STORAGE_KEY = 'marketmind.chart.manual-watch.v1';
const EXCHANGES = new Set(['NSE', 'BSE', 'NFO', 'BFO']);

export function manualWatchKey(item) {
  return `${item.kind}:${item.exchange || ''}:${item.symbol}`;
}

export function normalizeManualWatch(items) {
  if (!Array.isArray(items)) return [];
  const result = [];
  const seen = new Set();
  for (const raw of items) {
    if (!raw || !['index', 'stock'].includes(raw.kind)) continue;
    const symbol = String(raw.symbol || '').trim().toUpperCase();
    if (!/^[A-Z0-9&.-]{1,30}$/.test(symbol)) continue;
    const exchange = EXCHANGES.has(String(raw.exchange || '').toUpperCase()) ? String(raw.exchange).toUpperCase() : '';
    const item = {
      kind: raw.kind,
      symbol,
      label: String(raw.label || symbol).trim().slice(0, 80) || symbol,
      ...(raw.kind === 'stock' && exchange ? {exchange} : {}),
    };
    const key = manualWatchKey(item);
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(item);
    if (result.length === MAX_WATCHED_CHARTS) break;
  }
  return result;
}

export function addManualWatchItem(items, item) {
  const clean = normalizeManualWatch([item])[0];
  if (!clean) return normalizeManualWatch(items);
  return normalizeManualWatch([clean, ...(Array.isArray(items) ? items : [])]);
}

export function removeManualWatchItem(items, key) {
  return normalizeManualWatch(items).filter(item => manualWatchKey(item) !== key);
}

export function readManualWatch(storage) {
  try {
    return normalizeManualWatch(JSON.parse(storage?.getItem(STORAGE_KEY) || '[]'));
  } catch {
    return [];
  }
}

export function writeManualWatch(storage, items) {
  storage?.setItem(STORAGE_KEY, JSON.stringify(normalizeManualWatch(items)));
}

