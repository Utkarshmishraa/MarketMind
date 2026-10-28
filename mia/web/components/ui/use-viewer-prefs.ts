'use client';
// T-2114 / T-2115: the React side of the one viewer-preference store (lib/ui-core/viewer-prefs.js): a fold that
// remembers open / folded per viewer, and a grid's saved card order. Before mount (server render) the defaults apply;
// every write tells the other mounted folds and grids of the same key (PREFS_EVENT), so two views never disagree.
import {useCallback, useSyncExternalStore} from 'react';
import {LAYOUT} from '@/lib/ui-layout.js';
import {PREFS_EVENT, readFold, readOrder, writeFold, writeOrder} from '@/lib/ui-core/viewer-prefs.js';

function storage(): Storage | null {
  try { return typeof window === 'undefined' ? null : window.localStorage; } catch { return null; }
}
function subscribe(fn: () => void) {
  const onStorage = (e: StorageEvent) => { if (!e.key || e.key.startsWith('mm-ui-')) fn(); };
  window.addEventListener(PREFS_EVENT, fn);
  window.addEventListener('storage', onStorage);
  return () => { window.removeEventListener(PREFS_EVENT, fn); window.removeEventListener('storage', onStorage); };
}
const changed = () => window.dispatchEvent(new Event(PREFS_EVENT));

/** True on a phone width (layout.json bp.phone.maxWidth); false before mount. */
const phoneQuery = () => `(max-width: ${(LAYOUT as {bp: {phone: {maxWidth: number}}}).bp.phone.maxWidth}px)`;
function subscribeWidth(fn: () => void) {
  const mq = window.matchMedia?.(phoneQuery());
  mq?.addEventListener?.('change', fn);
  return () => mq?.removeEventListener?.('change', fn);
}
export function useIsPhone(): boolean {
  return useSyncExternalStore(subscribeWidth, () => Boolean(window.matchMedia?.(phoneQuery()).matches), () => false);
}

/**
 * [open, toggle, setOpen] for one fold. `scope` names the page or list ("desk", "trades", the grid's label), `id` the lane,
 * section or card. `defaultOpen` applies until the viewer folds or opens it once.
 */
export function useFold(scope: string, id: string, defaultOpen = true): [boolean, () => void, (open: boolean) => void] {
  const open = useSyncExternalStore(subscribe, () => readFold(storage(), scope, id, defaultOpen), () => defaultOpen);
  const set = useCallback((next: boolean) => { writeFold(storage(), scope, id, next); changed(); }, [scope, id]);
  const toggle = useCallback(() => set(!readFold(storage(), scope, id, defaultOpen)), [set, scope, id, defaultOpen]);
  return [open, toggle, set];
}

/** The {id: open} map of many folds of one scope (the Desk's lanes), plus a setter. */
export function useFoldMap(scope: string, ids: string[], defaults: (id: string) => boolean): [Record<string, boolean>, (id: string, open: boolean) => void] {
  const key = ids.join('|');
  const snap = useSyncExternalStore(subscribe, () => ids.map((id) => (readFold(storage(), scope, id, defaults(id)) ? '1' : '0')).join(''),
    () => ids.map((id) => (defaults(id) ? '1' : '0')).join(''));
  const map: Record<string, boolean> = {};
  key.split('|').forEach((id, i) => { if (id) map[id] = snap[i] === '1'; });
  const set = useCallback((id: string, open: boolean) => { writeFold(storage(), scope, id, open); changed(); }, [scope]);
  return [map, set];
}

/** [saved order or null, save(ids), reset()] for one grid. */
export function useSavedOrder(scope: string): [string[] | null, (ids: string[]) => void, () => void] {
  const raw = useSyncExternalStore(subscribe, () => JSON.stringify(readOrder(storage(), scope)), () => 'null');
  const saved = JSON.parse(raw) as string[] | null;
  const save = useCallback((ids: string[]) => { writeOrder(storage(), scope, ids); changed(); }, [scope]);
  const reset = useCallback(() => { writeOrder(storage(), scope, []); changed(); }, [scope]);
  return [saved, save, reset];
}

