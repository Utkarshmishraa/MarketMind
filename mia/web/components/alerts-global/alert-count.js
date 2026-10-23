'use client';
// T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"): an
// alert's "Open on Desk" opens the Desk on the alerted card. Pure helpers (tested in tests/alert-focus.test.jsx).
// T-1399: the top bar's Alerts button and its count store are retired: the Alert box is always visible in the rail.

/** /orchestrator?focus=<id>; 'latest' (the Desk's newest unacknowledged alert) when there is none. */
export function alertsHref(id) {
  return `/orchestrator?focus=${encodeURIComponent(id || 'latest')}`;
}
/** The focus request in a page's query string (null when there is none). */
export function focusFromSearch(search) {
  try { const v = new URLSearchParams(search || '').get('focus'); return v ? String(v).slice(0, 200) : null; } catch { return null; }
}
export const ALERT_FOCUS_EVENT = 'mm-alert-focus';
