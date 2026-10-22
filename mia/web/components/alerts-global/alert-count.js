'use client';
// T-1141 (owner 20 Oct: "alerts - direct navigation to incoming alerts from any page" in the top bar): the ONE count of
// unacknowledged banner alerts, published by useGlobalAlerts (which already owns them) and read by the top bar's Alerts
// button. No second poll and no second copy of the alert rules.
import {useSyncExternalStore} from 'react';

let count = 0, focusId = null;
const listeners = new Set();
export function publishAlertCount(n, newestId = null) {
  const next = Number.isFinite(n) && n > 0 ? n : 0;
  const id = next && newestId ? String(newestId) : null;
  if (next === count && id === focusId) return;
  count = next; focusId = id;
  listeners.forEach(l => l());
}
const subscribe = l => { listeners.add(l); return () => listeners.delete(l); };
export function useAlertCount() {
  return useSyncExternalStore(subscribe, () => count, () => 0);
}
/** T-1261: the id of the newest unacknowledged banner alert (null when none), for the Alerts button's link. */
export function useAlertFocusId() {
  return useSyncExternalStore(subscribe, () => focusId, () => null);
}

// T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"): the
// Alerts button opens the Desk on the alerted card. Pure helpers (tested in tests/t1205-alert-focus.test.js).
/** The newest of the banner items (smallest age; the first when no age is known). */
export function newestAlertId(items) {
  const list = (items || []).filter(i => i && i.id);
  if (!list.length) return null;
  const aged = list.filter(i => Number.isFinite(i.ageS)).sort((a, b) => a.ageS - b.ageS);
  return String((aged[0] || list[0]).id);
}
/** /orchestrator?focus=<id>; 'latest' (the Desk's newest unacknowledged alert) when the shell holds none. */
export function alertsHref(id) {
  return `/orchestrator?focus=${encodeURIComponent(id || 'latest')}`;
}
/** The focus request in a page's query string (null when there is none). */
export function focusFromSearch(search) {
  try { const v = new URLSearchParams(search || '').get('focus'); return v ? String(v).slice(0, 200) : null; } catch { return null; }
}
export const ALERT_FOCUS_EVENT = 'mm-alert-focus';
