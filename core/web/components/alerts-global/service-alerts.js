// T-2126 (owner 28 Oct: "service down = a critical alert"): the watchdog's service alerts in the ONE alert box. Pure;
// unit-tested in tests/t2126-service-alerts.test.jsx. The one alert service raises SERVICE_DOWN (producer watchdog,
// core/orchestrator/alerts/ops_facts.py) and the compact alerts view lists it with its `service` block (what failed,
// restarted or not, whether the owner's Restart button is offered). The Desk's alert rules (alerts-fx.js classify) are
// about trades and skip it, so this file turns those rows into candidate events and plans them with alerts-fx's OWN
// plan (acknowledgement, quiet window, flood, mute, freshness, new-firing rules) and its SERVICE_DOWN effect
// (T-2132: CRITICAL, the siren, a banner, kept until Seen; was a second definition here). Nothing here restarts anything: the button opens System's
// restart help (T-1519), which only ASKS the host watchdog.
// T-3190: a session's lost live data is its own kind, CAPTURE_LOSS (it was a SERVICE_DOWN), with a `capture` block
// (which symbols, how many minutes, whether tonight's archive read repairs it) and never a `service` block, so the alert
// box never offers a Restart for it (owner rule: a capture problem is an alert, never an automatic restart). Its urgency is
// its own alerts-fx effect (warn: watch on lib/urgency.ts), unit-tested in tests/t3190-capture-loss-alert.test.jsx.
import fx from './fx';
import {marketPhase} from '@/lib/poll-cadence';

export const SERVICE_EVENT = 'SERVICE_DOWN';   // T-2132: its effect lives in alerts-fx.js events (one rule, alerts.yaml tiers.system)
export const CAPTURE_EVENT = 'CAPTURE_LOSS';   // T-3190: its effect lives in alerts-fx.js events (alerts.yaml tiers.data)
export const DRIVE_EVENT = 'BACKUP_DRIVE_MISSING';   // T-3353: the external backup drive not attached, with its `drive` block
// T-3738: an official news source with no good read in session, with its `feed` block; silent (its alerts-fx effect has no sound)
export const FEED_EVENT = 'NEWS_SOURCE_SILENT';
const BLOCK_OF = {[SERVICE_EVENT]: 'service', [CAPTURE_EVENT]: 'capture', [DRIVE_EVENT]: 'drive', [FEED_EVENT]: 'feed'};
const DEDUPE_OF = {[SERVICE_EVENT]: (b) => `service|${str(b.service)}`, [DRIVE_EVENT]: (b) => `drive|${str(b.drive)}`,
  [FEED_EVENT]: (b) => `feed|${str(b.source)}`, [CAPTURE_EVENT]: (b) => `capture|${str(b.session)}`};

const str = (v) => (v === null || v === undefined ? '' : String(v));

/** The service and capture-loss alerts of a view=alerts payload as alerts-fx candidate events (each with its block). */
export function serviceEvents(monitor, now) {
  const out = [];
  for (const a of Array.isArray(monitor?.alerts) ? monitor.alerts : []) {
    const type = str(a?.event_type).toUpperCase();
    if (!a || !(a.alert_key || a.event_id)) continue;
    const key = BLOCK_OF[type], block = key ? a[key] : null;
    if (!block) continue;
    const at = Date.parse(a.event_at);
    out.push({id: str(a.alert_key || a.event_id), event: type, source: 'alert', type,
      symbol: '', positionId: '', tradingsymbol: '', at: Number.isFinite(at) ? at : null,
      ageS: Number.isFinite(at) ? Math.max(0, (now - at) / 1000) : Infinity,
      dedupe: DEDUPE_OF[type](block),
      detail: str(a.title), label: str(a.title), [key]: block});
  }
  return out;
}

/** alerts-fx plan of the service and capture-loss events in the caller's context; each effect keeps its block. */
export function planServiceEffects(monitor, now, ctx) {
  const events = serviceEvents(monitor, now);
  if (!events.length) return [];
  const block = new Map(events.map((e) => { const key = BLOCK_OF[e.type]; return [e.id, {[key]: e[key]}]; }));
  return fx.plan(events, ctx).map((e) => ({...e, ...block.get(e.id)}));
}

/** T-3190: the capture-loss alert's second line in plain words: how many symbols, how many minutes, and whether tonight's
 *  archive read can repair it (the server's own sentence). Pure. */
export function captureLossText(capture) {
  if (!capture) return '';
  const n = Number(capture.symbol_count) || 0, m = Number(capture.minutes) || 0;
  const what = [n ? `${n} symbol${n === 1 ? '' : 's'}` : '', m ? `${m} minute${m === 1 ? '' : 's'} lost` : ''].filter(Boolean).join(', ');
  const repair = str(capture.repair) || (capture.repair_tonight ? 'Can be repaired tonight from the archive.' : 'Cannot be repaired from the archive tonight.');
  return [what ? `${what[0].toUpperCase()}${what.slice(1)}.` : '', repair].filter(Boolean).join(' ');
}

/**
 * The restart offer inside the alert: the service name to restart, or null. Never on a read-only session, never when
 * the watchdog did not offer it (a stream incident, or a capture service inside the change freeze), and never for a
 * capture service (the collector) unless the market is known to be closed now (the shell's session answer; unknown
 * counts as in session).
 */
export function restartOffer(service, {readOnly, session} = {}) {
  if (readOnly !== false || !service || !service.restart_offer || service.kind === 'stream') return null;
  if (service.capture && marketPhase(session) !== 'off') return null;
  return str(service.service) || null;
}
