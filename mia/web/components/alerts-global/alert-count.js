'use client';
// T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"): an
// alert's "Open on Desk" opens the Desk on the alerted card. Pure helpers (tested in tests/alert-focus.test.jsx).
// T-2116: the header's alert icon opens and closes the alerts rail. T-1261 owner decision 30 Oct: action-tier alerts (a
// new idea, an activated idea) count on that icon too, and its click also takes the Desk to the alerted card and flashes
// it; with nothing waiting the rail says "No active alerts".

/** /orchestrator?focus=<id>; 'latest' (the Desk's newest unacknowledged alert) when there is none. */
export function alertsHref(id) {
  return `/orchestrator?focus=${encodeURIComponent(id || 'latest')}`;
}
/** The focus request in a page's query string (null when there is none). */
export function focusFromSearch(search) {
  try { const v = new URLSearchParams(search || '').get('focus'); return v ? String(v).slice(0, 200) : null; } catch { return null; }
}
export const ALERT_FOCUS_EVENT = 'mm-alert-focus';
export const DESK_PATH = '/orchestrator';
/** The rail's words when no alert waits (owner 30 Oct). */
export const NO_ACTIVE_ALERTS = 'No active alerts';

/** The Desk focus id of an Alert box list (critical first, then newest): the first item that has a Desk card, or null. */
export function deskFocusOf(items) {
  const hit = (items || []).find((item) => item && item.desk);
  return hit ? String(hit.focus || hit.id) : null;
}

/**
 * What one click on the header's alert icon does. summary: the Alert box's summary ({focus}); railOpen: the rail now;
 * pathname: this page. {rail: 'toggle', href, event}: the rail toggles as before (T-2116); when it OPENS and an alert
 * with a Desk card waits, the Desk goes to that card: on the Desk the focus event (`event` = its id), elsewhere a
 * navigation to `href` (/orchestrator?focus=<id>). Closing the rail never moves the page.
 */
export function alertsClick(summary, railOpen, pathname) {
  const id = !railOpen && summary?.focus ? String(summary.focus) : null;
  if (!id) return {rail: 'toggle', href: null, event: null};
  return pathname === DESK_PATH ? {rail: 'toggle', href: null, event: id} : {rail: 'toggle', href: alertsHref(id), event: null};
}
