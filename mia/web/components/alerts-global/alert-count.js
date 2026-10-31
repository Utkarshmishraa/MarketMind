'use client';
import {istClock} from '../../lib/ist-format';
import tradeFocus from '../../lib/trade-focus.js';
// T-1261 (owner 22 Oct: "when i click alerts i goto desk but nothing shows -- card should flash which has alert"): an
// alert's "Open on Desk" opens the Desk on the alerted card. Pure helpers (tested in tests/alert-focus.test.jsx).
// T-2116: the header's alert icon opens and closes the alerts rail. T-1261 owner decision 30 Oct: action-tier alerts (a
// new idea, an activated idea) count on that icon too, and its click also takes the Desk to the alerted card and flashes
// it; with nothing waiting the rail says "No active alerts".

/** /orchestrator?focus=<id>; 'latest' (the Desk's newest unacknowledged alert) when there is none. */
export function alertsHref(id) {
  return `/orchestrator?focus=${encodeURIComponent(id || 'latest')}`;
}
/**
 * T-2507: an alert on the trader's own trade opens that trade on Trades (/personal-trades?trade=<position id>), or Trades
 * sorted by risk when it names no position; the Desk (B2) has no trades lane. The same rule as the Desk's
 * (lib/trade-focus.js). `alert` = an alert effect ({positionId, category}); null = not your trade (it opens on the Desk).
 */
export function tradeLinkOf(alert) {
  const own = tradeFocus.alertOnOwnTrade({position_id: alert?.positionId, category: alert?.category});
  return own ? tradeFocus.tradeHref(alert.positionId) : null;
}
/** The focus request in a page's query string (null when there is none). */
export function focusFromSearch(search) {
  try { const v = new URLSearchParams(search || '').get('focus'); return v ? String(v).slice(0, 200) : null; } catch { return null; }
}
export const ALERT_FOCUS_EVENT = 'mm-alert-focus';
export const DESK_PATH = '/orchestrator';
/** The rail's words when no alert waits (owner 30 Oct). */
export const NO_ACTIVE_ALERTS = 'No active alerts';

/** T-2507 (design 8.4.7): the rail's "see all" opens the one alert history (Desk › Review › Alert history). */
export const ALERT_HISTORY_HREF = '/orchestrator?review=alerts';
/** T-2507 (design 8.4.6): when this viewer last opened the alerts rail (a per-browser convenience, never shared). */
export const ALERTS_SEEN_KEY = 'mm.alerts.seenAt';

/**
 * The header strip's Alerts chip: "2 need you", "· 1 new since 10:42" (alerts that arrived after this viewer last opened
 * the rail). `summary` = the Alert box summary ({open, state, times: arrival times of the open alerts}); `seenAt` = ms
 * or null (never opened: nothing is called new).
 */
export function alertsChipView(summary, seenAt = null) {
  const open = Math.max(0, Number(summary?.open) || 0);
  const state = summary?.state || 'loading';
  const times = Array.isArray(summary?.times) ? summary.times.filter(Number.isFinite) : [];
  const fresh = Number.isFinite(seenAt) ? times.filter(t => t > seenAt).length : 0;
  const since = Number.isFinite(seenAt) ? istClock(seenAt) : '';
  const text = state === 'loading' ? 'Alerts …' : state === 'unreadable' && !open ? 'Alerts not read' : open ? `${open} need${open === 1 ? 's' : ''} you` : 'No alerts';
  return {text, open, tone: Number(summary?.critical) ? 'crit' : open ? 'act' : 'info', fresh: fresh ? `${fresh} new since ${since}` : '',
    title: `${open ? `${open} alert${open === 1 ? '' : 's'} need${open === 1 ? 's' : ''} you` : 'No alert needs you'}${fresh ? `; ${fresh} arrived since you last looked (${since})` : ''}. Click to open the alerts.`};
}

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
  return pathname === DESK_PATH ? {rail: 'toggle', href: null, event: id} : {rail: 'go', href: alertsHref(id), event: null};
}
