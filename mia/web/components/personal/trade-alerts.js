// T-1184 (owner 24 Oct 2026, spec 7.1): the alerts about your own positions live here, on Personal Trades, not on the
// Desk (the Desk is system alerts only). Read from the shell's one alerts feed (alerts-global/monitor-feed.js, the
// compact GET /monitor?view=alerts answer the header already polls): no request of its own. Which alert is about your
// own trade is the one rule (lib/personal-alert.js isPersonalAlert; T-1697: its own file, so this page no longer
// downloads the Desk's row model for it). Display only: acknowledging stays in the header's Alert box; nothing here is an order.
import personalAlert from '@/lib/personal-alert.js';
import {istClock, istDateKey} from '@/lib/ist-format';
import {plainLabel} from '@/lib/ui-core/plain-words.js';
import {kiteDisplayName} from '@/lib/personal-trades';

const TONE = {critical: 'crit', action: 'act', info: 'calm'};
export const TRADE_ALERTS_MAX = 20;

/** {rows: [{id, time, name, what, tone}], more, state: 'ok' | 'loading' | 'unavailable', reason} for today's alerts on
 *  your trades, newest first. `feed` = useMonitorFeed() ({data, error}); `now` = epoch ms (fixed in tests). */
export function tradeAlertsView(feed, now) {
  const f = feed || {};
  if (!f.data) return {rows: [], more: 0, state: f.error ? 'unavailable' : 'loading', reason: f.error || ''};
  const today = istDateKey(now);
  const mine = (Array.isArray(f.data.alerts) ? f.data.alerts : [])
    .filter(a => a && personalAlert.isPersonalAlert({latest: a}) && istDateKey(a.event_at) === today)
    .sort((a, b) => Date.parse(b.event_at || 0) - Date.parse(a.event_at || 0));
  const rows = mine.slice(0, TRADE_ALERTS_MAX).map(a => ({
    id: String(a.event_id || a.alert_key || `${a.event_type}:${a.event_at}`),
    time: istClock(a.event_at) || '—',
    name: a.display_name || kiteDisplayName({tradingsymbol: a.name || a.tradingsymbol || a.symbol}) || 'your position',
    what: plainLabel(a.event_type || a.kind || 'alert'), tone: TONE[String(a.tier || '').toLowerCase()] || 'calm',
  }));
  return {rows, more: Math.max(0, mine.length - rows.length), state: 'ok', reason: f.error ? `last answer kept (${f.error})` : ''};
}
