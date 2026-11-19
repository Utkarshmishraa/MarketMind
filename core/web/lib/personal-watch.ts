// T-3758: your own watch list kept on the server (the Tracker's table user_watch, core/trades/personal_watch.py), so Charts
// and every device read the same names. Evidence only: a watched name is never an idea, an alert or an order. Reads go
// through the one JSON reader; writes through the same-origin write proxy (the service token is attached server-side).
import {trackerBaseUrl} from './backend-transport';
import {getJson} from './get-json';

const PATH = '/api/trades/personal/watch';
export const WATCH_KEY = ['trades', 'personal-watch'] as const;

export type WatchItem = {kind: 'index' | 'stock'; symbol: string; label: string; exchange?: string; note?: string; key?: string};
export type WatchList = {items: WatchItem[]; imported: boolean; count?: number; max?: number};

/** The served list as the Charts rail draws it: {kind, symbol, label, exchange?} newest first (the server's order). */
export function watchItems(body: Partial<WatchList> | null | undefined): WatchItem[] {
  return (Array.isArray(body?.items) ? body!.items! : []).map(i => ({
    kind: i.kind, symbol: i.symbol, label: i.label || i.symbol, ...(i.exchange ? {exchange: i.exchange} : {}), ...(i.note ? {note: i.note} : {})}));
}

export function getWatchList(): Promise<WatchList> {
  return getJson<WatchList>(`${trackerBaseUrl()}${PATH}`, {timeoutMs: 8000});
}

async function write(method: 'POST' | 'DELETE', path: string, body?: unknown): Promise<WatchList> {
  let res: Response;
  try {
    res = await fetch(`${trackerBaseUrl()}${path}`, {method, cache: 'no-store',
      ...(body === undefined ? {} : {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})});
  } catch { throw new Error('Your watch list could not be reached'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data?.detail === 'string' && data.detail ? data.detail : `Your watch list could not be saved (${res.status})`);
  return data as WatchList;
}

export const addWatch = (item: WatchItem) => write('POST', PATH, {item: {kind: item.kind, symbol: item.symbol, label: item.label, ...(item.exchange ? {exchange: item.exchange} : {})}});
/** The one-time import of the old browser list: marks the import done on the server even when that list was empty. */
export const importWatch = (items: WatchItem[]) => write('POST', PATH, {source: 'BROWSER_IMPORT', items});
export const removeWatch = (key: string) => write('DELETE', `${PATH}/${encodeURIComponent(key)}`);
