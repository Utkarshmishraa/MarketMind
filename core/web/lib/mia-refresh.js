// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
'use client';
// 6 Oct (layered header): ONE refresh control for the whole app, in the header status strip.
//
// Contract (any page may subscribe; nothing else is needed):
//   - The header button dispatches   window event 'mia-refresh'   (detail: {source, at}).
//     A page reloads its own data when it hears it:   useMiaRefresh(load)   (or addEventListener('mia-refresh', ...)).
//   - After a page has fetched fresh data it may report it:   markRefreshed()   (window event 'mia-refreshed', detail {at}),
//     so the header's "refreshed 15 s ago" reflects real data, not only the click.
//   - React Query pages need nothing: the shell also invalidates every query on 'mia-refresh' (QueryProvider).
// Read-only: a refresh only re-reads data. It never changes a mode, an approval, a setting or an order.
import {useEffect, useRef} from 'react';

export const MIA_REFRESH_EVENT = 'mia-refresh';
export const MIA_REFRESHED_EVENT = 'mia-refreshed';

const fire = (name, detail) => {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent(name, {detail}));
};

/** Ask every mounted page to reload its data (the header refresh button calls this). */
export function requestRefresh(source = 'header') {
  fire(MIA_REFRESH_EVENT, {source, at: Date.now()});
}

/** Report that the page now shows data fetched at `at` (default now). */
export function markRefreshed(at = Date.now()) {
  const value = at instanceof Date ? at.getTime() : Number(at);
  fire(MIA_REFRESHED_EVENT, {at: Number.isFinite(value) ? value : Date.now()});
}

/** Run `callback` whenever the header refresh fires. The latest callback is used; no re-subscription per render. */
export function useMiaRefresh(callback) {
  const ref = useRef(callback);
  ref.current = callback;
  useEffect(() => {
    const onRefresh = (event) => { if (typeof ref.current === 'function') ref.current(event?.detail); };
    window.addEventListener(MIA_REFRESH_EVENT, onRefresh);
    return () => window.removeEventListener(MIA_REFRESH_EVENT, onRefresh);
  }, []);
}
