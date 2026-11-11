'use client';
// Owner 12 Nov 2026 ("clicking them should open the heatmap with their name"): /dashboard?heatmap=SYMBOL opens the
// Dashboard with the heatmap on that stock: its tile and its sector stand out and the map scrolls into view. A pick's
// name on the Dashboard itself sets the same focus in place (the address follows, so it can be shared).
import {useCallback, useEffect, useState} from 'react';

export const HEATMAP_PARAM = 'heatmap';

/** The focused stock and its sector in the drawn groups: {symbol, sector}; null when nothing is focused. The sector is
 *  '' while the stock is not on the map (the map then switches index, Dashboard.jsx). */
export function heatFocus(groups, symbol) {
  const want = String(symbol || '').trim().toUpperCase();
  if (!want) return null;
  for (const g of groups || []) {
    const hit = (g.items || []).find(i => String(i.symbol).toUpperCase() === want);
    if (hit) return {symbol: hit.symbol, sector: hit.sector || g.name || ''};
  }
  return {symbol: want, sector: ''};
}

/** The symbol named in a query string, or ''. */
export const focusFromSearch = search => (new URLSearchParams(search || '').get(HEATMAP_PARAM) || '').trim().toUpperCase();

/** [focus, setFocus]: read from the address after mount; setting it updates the address and scrolls to the map. */
export function useHeatFocus() {
  const [focus, setState] = useState('');
  useEffect(() => { setState(focusFromSearch(window.location.search)); }, []);
  useEffect(() => {
    if (!focus) return undefined;
    const frame = requestAnimationFrame(() => {
      const card = document.querySelector('[data-card="heat"]');
      card?.scrollIntoView({block: 'start'});
      card?.querySelector('[data-focus]')?.focus({preventScroll: true});
    });
    return () => cancelAnimationFrame(frame);
  }, [focus]);
  const setFocus = useCallback(symbol => {
    const next = String(symbol || '').trim().toUpperCase();
    setState(next);
    try {
      const url = new URL(window.location.href);
      if (next) url.searchParams.set(HEATMAP_PARAM, next); else url.searchParams.delete(HEATMAP_PARAM);
      window.history.replaceState(window.history.state, '', url);
    } catch { /* the address is a convenience; the focus is set */ }
  }, []);
  return [focus, setFocus];
}
