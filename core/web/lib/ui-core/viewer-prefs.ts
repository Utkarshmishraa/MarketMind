// T-2114 / T-2115 (owner 28-29 Oct 2026, docs/reviews/2026-10-28-ui-rethink.md B5, B6): the ONE store of a viewer's
// layout choices: which lanes, sections and cards are folded, and the order of the cards they dragged. Kept per viewer in
// the browser (its local storage) under versioned keys; a blocked or full storage (private window, an embedded preview) never
// breaks a page: reads fall back to the defaults and a failed write is only lost. Pure ES module: the storage is passed
// in, so tests use a plain object and the React hooks (components/ui/use-viewer-prefs.ts) pass the page's local storage.
// A layout preference is never a trading value: nothing here reaches a service.
import {ist} from './age.js';

type Store = Pick<Storage, 'getItem' | 'setItem'> | null | undefined;
type PrefMap = Record<string, unknown>;

export const PREFS_VERSION = 1;
export const FOLD_KEY = `mm-ui-folds:v${PREFS_VERSION}`;
export const ORDER_KEY = `mm-ui-order:v${PREFS_VERSION}`;
/** The window event every write sends, so each mounted fold or grid of the same key follows a change made elsewhere. */
export const PREFS_EVENT = 'mm-ui-prefs';

function readMap(storage: Store, key: string): PrefMap {
  try {
    const raw = storage ? storage.getItem(key) : null;
    const v = raw ? JSON.parse(raw) : null;
    return v && typeof v === 'object' && !Array.isArray(v) ? v : {};
  } catch {
    return {};   // unreadable or blocked storage: the defaults apply
  }
}

function writeMap(storage: Store, key: string, map: PrefMap): boolean {
  try {
    if (!storage) return false;
    storage.setItem(key, JSON.stringify(map));
    return true;
  } catch {
    return false;   // full or blocked storage: the choice holds for this page view only
  }
}

const slot = (scope: string, id: string): string => `${scope}/${id}`;

/** True = open. The viewer's saved choice for this fold, else `defaultOpen`. */
export function readFold(storage: Store, scope: string, id: string, defaultOpen?: unknown): boolean {
  const v = readMap(storage, FOLD_KEY)[slot(scope, id)];
  return typeof v === 'boolean' ? v : Boolean(defaultOpen);
}

export function writeFold(storage: Store, scope: string, id: string, open: unknown): boolean {
  const map = readMap(storage, FOLD_KEY);
  map[slot(scope, id)] = Boolean(open);
  return writeMap(storage, FOLD_KEY, map);
}

/** The saved card order of one grid (an id list), or null when the viewer never reordered it. */
export function readOrder(storage: Store, scope: string): string[] | null {
  const v = readMap(storage, ORDER_KEY)[scope];
  return Array.isArray(v) && v.every((x) => typeof x === 'string') ? v : null;
}

export function writeOrder(storage: Store, scope: string, ids: readonly unknown[] | null | undefined): boolean {
  const map = readMap(storage, ORDER_KEY);
  if (ids && ids.length) map[scope] = ids.map(String); else delete map[scope];
  return writeMap(storage, ORDER_KEY, map);
}

/** T-2340: a page's on / off switches (the Charts toolbar's lines and levels), one map per scope under one key. */
export const TOGGLE_KEY = `mm-ui-toggles:v${PREFS_VERSION}`;

/**
 * The page's items in the viewer's order. The slots the saved ids hold in the page's own order are refilled with those
 * items in the saved order; an item the viewer never placed (a new card) keeps the page's slot, so an act-now card that
 * appears later still lands where the page puts it. Items are never dropped or duplicated.
 */
export function applyOrder<T>(items: readonly T[] | null | undefined, saved: readonly unknown[] | null | undefined,
  idOf: (x: T) => unknown = (x) => (x as {id?: unknown}).id): T[] {
  const list: T[] = Array.isArray(items) ? (items as T[]) : [];
  if (!Array.isArray(saved) || !saved.length) return list;
  const rank = new Map<unknown, number>(saved.map((id, i) => [id, i]));
  const known = list.filter((x) => rank.has(idOf(x))).sort((a, b) => (rank.get(idOf(a)) as number) - (rank.get(idOf(b)) as number));
  let k = 0;
  return list.map((x) => (rank.has(idOf(x)) ? known[k++] : x));
}

/**
 * The cards the viewer placed himself (owner 19 Nov 2026: the grid's best fit keeps a card he dragged where he put it).
 * `shown` = the cards in the order drawn, `page` = in the page's own order. A saved order only says where every card
 * stands, so the cards he moved are the ones outside the longest run that still keeps the page's order: the others
 * never moved relative to each other. Returns the ids; empty when the order is the page's own.
 */
export function placedByViewer<T>(shown: readonly T[], page: readonly T[]): Set<T> {
  const rank = new Map<T, number>(page.map((id, i) => [id, i]));
  const seq = shown.map((id) => rank.get(id) ?? -1);
  // longest increasing subsequence of the page ranks in the drawn order (n is a page's card count: a few dozen at most)
  const len: number[] = [], prev: number[] = [];
  let bestEnd = -1;
  seq.forEach((v, i) => {
    len[i] = 1; prev[i] = -1;
    for (let j = 0; j < i; j += 1) if (seq[j] < v && len[j] + 1 > len[i]) { len[i] = len[j] + 1; prev[i] = j; }
    if (bestEnd < 0 || len[i] > len[bestEnd]) bestEnd = i;
  });
  const kept = new Set<number>();
  for (let i = bestEnd; i >= 0; i = prev[i]) kept.add(i);
  return new Set(shown.filter((_, i) => !kept.has(i)));
}

/** The id list with `id` moved to index `to` (clamped). Unchanged when the id is not in it. */
export function moveTo<T>(ids: readonly T[], id: T, to: number): T[] {
  const from = ids.indexOf(id);
  if (from < 0) return ids.slice();
  const out = ids.slice();
  out.splice(from, 1);
  out.splice(Math.max(0, Math.min(out.length, to)), 0, id);
  return out;
}

/** One keyboard step: `delta` -1 = earlier, +1 = later. */
export function moveBy<T>(ids: readonly T[], id: T, delta: number): T[] {
  const from = ids.indexOf(id);
  return from < 0 ? ids.slice() : moveTo(ids, id, from + delta);
}

/** The latest of a list of times (ISO text, epoch ms or s), as epoch ms; null when none is readable. */
export function newestTime(values: Iterable<unknown> | null | undefined): number | null {
  let best: number | null = null;
  for (const v of values || []) {
    const n = typeof v === 'number' ? (v < 1e12 ? v * 1000 : v) : v ? Date.parse(v as string) : NaN;
    if (Number.isFinite(n) && (best === null || n > best)) best = n;
  }
  return best;
}

/** A folded lane's summary: "3 · newest HH:MM" (IST), or '' when there is nothing to say. */
export function foldSummary(count: unknown, newest: unknown): string {
  const n = typeof count === 'number' ? String(count) : '';
  const t = Number.isFinite(newest) && (newest as number) > 0 ? ist(newest) : '';
  return [n, t ? `newest ${t}` : ''].filter(Boolean).join(' · ');
}
