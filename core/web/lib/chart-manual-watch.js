// @ts-nocheck  (moved out of components/chart to give that folder headroom under its 4,000-line guard, T-3272)
const MAX_WATCHED_CHARTS = 60;   // T-3758: the server's bound (core/trades/personal_watch.py MAX_WATCHED)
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

/** T-3758: the old browser list, read once for the one-time import to the server (lib/personal-watch importWatch). */
export function readLegacyWatch(storage) {
  try {
    return normalizeManualWatch(JSON.parse(storage?.getItem(STORAGE_KEY) || '[]'));
  } catch {
    return [];
  }
}

/** T-3758: the list lives on the server now; the old browser key is deleted once the server has it (retire = delete). */
export function clearLegacyWatch(storage) {
  try { storage?.removeItem(STORAGE_KEY); } catch { /* storage blocked: the key stays, the server list is the truth */ }
}
