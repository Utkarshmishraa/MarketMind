'use client';
import { useEffect, useState } from 'react';
import s from './MarketInsight.module.css';
import MarketInsight from './MarketInsight';
import MarketInsightV2 from './v2/MarketInsightV2';
import { parseDeepLink } from './v2/model';

// T-392: the v2 layout ("context first, then questions") sits behind a switch until the user accepts it on the live
// machine. ?mi=v2 / ?mi=v1 choose for this visit; the toggle button remembers the choice in this browser
// (localStorage, wrapped: a private window or blocked storage falls back to v2). Default: v2 since D-30 (9 Oct).
// The stored value is a layout name only, nothing sensitive.

export const LAYOUT_KEY = 'marketmind.market-insight.layout';

export function layoutFromQuery(value) {
  const v = String(Array.isArray(value) ? value[0] : value || '').toLowerCase();
  return v === 'v2' ? 'v2' : v === 'v1' ? 'v1' : null;
}

export function readStoredLayout(storage) {
  try {
    const st = storage === undefined ? window.localStorage : storage;
    return layoutFromQuery(st?.getItem(LAYOUT_KEY));
  } catch {
    return null;
  }
}

export function writeStoredLayout(value, storage) {
  try {
    const st = storage === undefined ? window.localStorage : storage;
    st?.setItem(LAYOUT_KEY, value);
    return true;
  } catch {
    return false;
  }
}

/** The layout to show: the query wins for this visit, then the remembered toggle, then the current page. */
export function chooseLayout(query, stored) {
  return layoutFromQuery(query) || layoutFromQuery(stored) || 'v2';   // D-30 (user, 9 Oct 2026): v2 is the default
}

export function LayoutToggle({ layout, onChange }) {
  return (
    <div className={`${s.notice} ${layout === 'v2' ? s.noticeCompact : ''}`} role="region" aria-label="Page layout">
      {layout === 'v2'
        ? <>v2 · </>
        : <>A new layout of this page is in preview: context first, then five questions, charts on request. </>}
      <button type="button" className={layout === 'v2' ? s.noticeLink : s.btn} onClick={() => onChange(layout === 'v2' ? 'v1' : 'v2')}>
        {layout === 'v2' ? 'Back to old page' : 'Use the new layout (v2)'}
      </button>
    </div>
  );
}

export default function MarketInsightSwitch({ searchParams = {} }) {
  const fromQuery = layoutFromQuery(searchParams?.mi);
  // Undecided (null) until mounted when the URL does not say: the stored choice lives in the browser only, and
  // rendering the current page first would start its polls just to stop them.
  const [layout, setLayout] = useState(fromQuery);
  useEffect(() => { if (!fromQuery) setLayout(chooseLayout(null, readStoredLayout())); }, [fromQuery]);
  const change = next => {
    writeStoredLayout(next);
    try {
      const url = new URL(window.location.href);
      url.searchParams.set('mi', next);
      window.history.replaceState(null, '', url.toString());
    } catch { /* URL update is a convenience only */ }
    setLayout(next);
  };
  if (!layout) return null;
  // One wrapper: the app shell gives each direct child of its content area the full height.
  return (
    <div data-market-insight-layout={layout}>
      {layout === 'v2' ? <MarketInsightV2 initial={parseDeepLink(searchParams)} layoutToggle={<LayoutToggle layout={layout} onChange={change} />} />
        : <><LayoutToggle layout={layout} onChange={change} /><div style={{ height: 10 }} aria-hidden="true" /><MarketInsight /></>}
    </div>
  );
}
