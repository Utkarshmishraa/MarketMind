// T-2592 (target architecture view 03): THE alert view-model of the web app. The alert rail, the header's Alerts chip, the
// Desk (lanes, rows, case file, the Alerts-button focus) and Trades ("Alerts on your trades", the Needs you section) take
// these rules from here; no component keeps a copy. Inputs are the tab's one /monitor answer (alerts-global/monitor-feed,
// hooks/query-core DATASETS.monitor) and what the caller already holds (acknowledgements, the last-seen time).
//   needsYouTier / needsYou   an alert, alert group or trade chip needs you: a critical or action tier, not acknowledged
//   isCriticalTier            the critical tier (both wire spellings)
//   railCounts                the rail's "N need you" and its critical count from the rail's open list
//   newSince                  "N new since HH:MM": the items that arrived after this viewer last looked
//   tradeAlertLines           today's alerts on your own trades, newest first (Trades > Alerts on your trades)
// Pure: no fetch, storage or clock (the caller passes `now`). Decision support only: nothing here acknowledges, orders
// or hides an alert.
import personalAlert from './personal-alert.js';
import {istClock, istDateKey} from './ist-format.js';

const NEEDS_YOU_TIERS = new Set(['critical', 'action']);
const CRITICAL_TIERS = new Set(['critical', 'crit']);
const tierOf = tier => String(tier || '').toLowerCase();

/** A tier that asks the trader to act now: critical or action (information is folded). */
export function needsYouTier(tier) { return NEEDS_YOU_TIERS.has(tierOf(tier)); }
/** An alert (or alert group, or row chip) with a `tier` that needs you: that tier, and not acknowledged. */
export function needsYou(alert, acked = false) { return !acked && needsYouTier(alert && alert.tier); }
/** The critical tier, in either spelling the wire uses. */
export function isCriticalTier(tier) { return CRITICAL_TIERS.has(tierOf(tier)); }

/** Owner 16 Nov 2026: THE act-now rule of the banner and of every sound (components/alerts-global/surfaces.js). An
 *  alerts-fx effect is act now when it is still open and is a verified idea (Ready, verified, not folded into another
 *  alert), a critical alert on your money, or a target reached on your trade. A new or watch idea, a near level, a
 *  service or data alert is not: it waits in the live list or the history, silent. */
export function actNowEffect(e) {
  if (!e || e.visual === 'none' || e.service || e.capture || e.drive) return false;
  // a window's one group notice rings for its ideas: act now when one of them is verified
  if (e.flow === 'group') return (Array.isArray(e.members) ? e.members : []).some((m) => m && m.verified === true && !m.lapsed);
  if (e.everyEvent === true) return e.verified === true && !e.lapsed && e.flow !== 'grouped' && e.flow !== 'joined';
  return e.severity === 'critical' || ACT_NOW_EVENTS.has(e.event);
}
// a target reached, or your open positions not being watched at all
const ACT_NOW_EVENTS = new Set(['TARGET_HIT', 'WATCH_LOST', 'MONITORING_FAILED', 'QUOTE_STALE']);

/** The rail's counts: every item of its open list (unacknowledged, not snoozed, not information) needs you; the
 *  critical ones are counted apart (the header chip turns red). `items` = the rail's open list ({tier: crit|act|...}). */
export function railCounts(items) {
  const list = Array.isArray(items) ? items : [];
  return {needYou: list.length, critical: list.filter(i => i && isCriticalTier(i.tier)).length};
}

/** T-2847: today's alerts from the server's one alert record (GET /monitor `alert_stats`, ideas alert_budget
 *  compute_stats over the same alerts the bell draws): `needYou` = the alerts of the tiers that need you (the record's
 *  count_tiers, critical and action: the bell's tiers), counted as the bell groups them; `info` = information alerts
 *  (no sound, folded on the bell). null when the answer carries no record (unknown, never 0). */
export function alertsToday(stats) {
  if (!stats || typeof stats !== 'object') return null;
  const by = stats.groups_by_tier && typeof stats.groups_by_tier === 'object' ? stats.groups_by_tier : stats.by_tier;
  if (!by || typeof by !== 'object') return null;
  const tiers = Array.isArray(stats.count_tiers) && stats.count_tiers.length ? stats.count_tiers : [...NEEDS_YOU_TIERS];
  const n = t => Math.max(0, Number(by[t]) || 0);
  return {day: stats.day || null, needYou: tiers.reduce((s, t) => s + n(t), 0), critical: n('critical'),
    info: tiers.includes('info') ? 0 : n('info')};
}

/** What arrived since this viewer last looked: `times` = arrival times (epoch ms), `since` = the last look (ms, or null:
 *  never looked, so nothing is new). {count, at: the last look as HH:MM (IST), text: "2 new since HH:MM" | ''}. */
export function newSince(times, since) {
  if (!Number.isFinite(since)) return {count: 0, at: '', text: ''};
  const count = (Array.isArray(times) ? times : []).filter(t => Number.isFinite(t) && t > since).length;
  const at = istClock(since);
  return {count, at, text: count ? `${count} new since ${at}` : ''};
}

const TRADE_TONE = {critical: 'crit', action: 'act', info: 'calm'};
export const TRADE_ALERTS_MAX = 20;

/** T-1184: {rows: [{id, time, name, what, tone}], more, state: 'ok' | 'loading' | 'unavailable', reason} for today's
 *  alerts on your trades, newest first. `feed` = useMonitorFeed() ({data, error}); `now` = epoch ms (fixed in tests).
 *  Which alert is about your own trade is lib/personal-alert.js isPersonalAlert. The page passes its own name and word
 *  formats (`nameOf(tradingsymbol)`, `wordOf(event type)`), so the shell and the Desk, which use the rules above, never
 *  download the Trades formatting code. */
export function tradeAlertLines(feed, now, {nameOf = s => s, wordOf = s => s} = {}) {
  const f = feed || {};
  if (!f.data) return {rows: [], more: 0, state: f.error ? 'unavailable' : 'loading', reason: f.error || ''};
  const today = istDateKey(now);
  const mine = (Array.isArray(f.data.alerts) ? f.data.alerts : [])
    .filter(a => a && personalAlert.isPersonalAlert({latest: a}) && istDateKey(a.event_at) === today)
    .sort((a, b) => Date.parse(b.event_at || 0) - Date.parse(a.event_at || 0));
  const rows = mine.slice(0, TRADE_ALERTS_MAX).map(a => ({
    id: String(a.event_id || a.alert_key || `${a.event_type}:${a.event_at}`),
    time: istClock(a.event_at) || '—',
    name: a.display_name || nameOf(a.name || a.tradingsymbol || a.symbol) || 'your position',
    what: wordOf(a.event_type || a.kind || 'alert'), tone: TRADE_TONE[tierOf(a.tier)] || 'calm',
  }));
  return {rows, more: Math.max(0, mine.length - rows.length), state: 'ok', reason: f.error ? `last answer kept (${f.error})` : ''};
}
