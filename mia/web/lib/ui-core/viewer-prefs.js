// T-2114 / T-2115 (owner 28-29 Oct 2026, docs/reviews/2026-10-28-ui-rethink.md B5, B6): the ONE store of a viewer's
// layout choices: which lanes, sections and cards are folded, and the order of the cards they dragged. Kept per viewer in
// the browser (its local storage) under versioned keys; a blocked or full storage (private window, an embedded preview) never
// breaks a page: reads fall back to the defaults and a failed write is only lost. Pure ES module: the storage is passed
// in, so tests use a plain object and the React hooks (components/ui/use-viewer-prefs.ts) pass the page's local storage.
// A layout preference is never a trading value: nothing here reaches a service.
import {ist} from './age.js';

export const PREFS_VERSION = 1;
export const FOLD_KEY = `mm-ui-folds:v${PREFS_VERSION}`;
export const ORDER_KEY = `mm-ui-order:v${PREFS_VERSION}`;
/** The window event every write sends, so each mounted fold or grid of the same key follows a change made elsewhere. */
export const PREFS_EVENT = 'mm-ui-prefs';

function readMap(storage, key) {
  try {
    const raw = storage ? storage.getItem(key) : null;
    const v = raw ? JSON.parse(raw) : null;
    return v && typeof v === 'object' && !Array.isArray(v) ? v : {};
  } catch {
    return {};   // unreadable or blocked storage: the defaults apply
  }
}

function writeMap(storage, key, map) {
  try {
    if (!storage) return false;
    storage.setItem(key, JSON.stringify(map));
    return true;
  } catch {
    return false;   // full or blocked storage: the choice holds for this page view only
  }
}

const slot = (scope, id) => `${scope}/${id}`;

/** True = open. The viewer's saved choice for this fold, else `defaultOpen`. */
export function readFold(storage, scope, id, defaultOpen) {
  const v = readMap(storage, FOLD_KEY)[slot(scope, id)];
  return typeof v === 'boolean' ? v : Boolean(defaultOpen);
}

export function writeFold(storage, scope, id, open) {
  const map = readMap(storage, FOLD_KEY);
  map[slot(scope, id)] = Boolean(open);
  return writeMap(storage, FOLD_KEY, map);
}

/** The saved card order of one grid (an id list), or null when the viewer never reordered it. */
export function readOrder(storage, scope) {
  const v = readMap(storage, ORDER_KEY)[scope];
  return Array.isArray(v) && v.every((x) => typeof x === 'string') ? v : null;
}

export function writeOrder(storage, scope, ids) {
  const map = readMap(storage, ORDER_KEY);
  if (ids && ids.length) map[scope] = ids.map(String); else delete map[scope];
  return writeMap(storage, ORDER_KEY, map);
}

/** T-2340: a page's on / off switches (the Charts toolbar's lines and levels), one map per scope under one key. */
export const TOGGLE_KEY = `mm-ui-toggles:v${PREFS_VERSION}`;

/**
 * The viewer's switches of one scope over `defaults` ({id: boolean}): only the ids the page offers today and only
 * boolean values are taken from storage, so a retired or garbled switch never reaches the page.
 */
export function readToggles(storage, scope, defaults) {
  const saved = readMap(storage, TOGGLE_KEY)[scope];
  const out = {...defaults};
  if (saved && typeof saved === 'object') for (const id of Object.keys(out)) if (typeof saved[id] === 'boolean') out[id] = saved[id];
  return out;
}

export function writeToggles(storage, scope, toggles) {
  const map = readMap(storage, TOGGLE_KEY);
  map[scope] = Object.fromEntries(Object.entries(toggles || {}).filter(([, v]) => typeof v === 'boolean'));
  return writeMap(storage, TOGGLE_KEY, map);
}

/**
 * The page's items in the viewer's order. The slots the saved ids hold in the page's own order are refilled with those
 * items in the saved order; an item the viewer never placed (a new card) keeps the page's slot, so an act-now card that
 * appears later still lands where the page puts it. Items are never dropped or duplicated.
 */
export function applyOrder(items, saved, idOf = (x) => x.id) {
  const list = Array.isArray(items) ? items : [];
  if (!Array.isArray(saved) || !saved.length) return list;
  const rank = new Map(saved.map((id, i) => [id, i]));
  const known = list.filter((x) => rank.has(idOf(x))).sort((a, b) => rank.get(idOf(a)) - rank.get(idOf(b)));
  let k = 0;
  return list.map((x) => (rank.has(idOf(x)) ? known[k++] : x));
}

/** The id list with `id` moved to index `to` (clamped). Unchanged when the id is not in it. */
export function moveTo(ids, id, to) {
  const from = ids.indexOf(id);
  if (from < 0) return ids.slice();
  const out = ids.slice();
  out.splice(from, 1);
  out.splice(Math.max(0, Math.min(out.length, to)), 0, id);
  return out;
}

/** One keyboard step: `delta` -1 = earlier, +1 = later. */
export function moveBy(ids, id, delta) {
  const from = ids.indexOf(id);
  return from < 0 ? ids.slice() : moveTo(ids, id, from + delta);
}

/** The latest of a list of times (ISO text, epoch ms or s), as epoch ms; null when none is readable. */
export function newestTime(values) {
  let best = null;
  for (const v of values || []) {
    const n = typeof v === 'number' ? (v < 1e12 ? v * 1000 : v) : v ? Date.parse(v) : NaN;
    if (Number.isFinite(n) && (best === null || n > best)) best = n;
  }
  return best;
}

/** A folded lane's summary: "3 · newest HH:MM" (IST), or '' when there is nothing to say. */
export function foldSummary(count, newest) {
  const n = typeof count === 'number' ? String(count) : '';
  const t = Number.isFinite(newest) && newest > 0 ? ist(newest) : '';
  return [n, t ? `newest ${t}` : ''].filter(Boolean).join(' · ');
}
