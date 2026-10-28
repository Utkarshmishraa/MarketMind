// T-2126 (owner 28 Oct: "service down = a critical alert"): the watchdog's service alerts in the ONE alert box. Pure;
// unit-tested in tests/t2126-service-alerts.test.jsx. The one alert service raises SERVICE_DOWN (producer watchdog,
// mia/orchestrator/alerts/ops_facts.py) and the compact alerts view lists it with its `service` block (what failed,
// restarted or not, whether the owner's Restart button is offered). The Desk's alert rules (alerts-fx.js classify) are
// about trades and skip it, so this file turns those rows into candidate events and plans them with alerts-fx's OWN
// plan (acknowledgement, quiet window, flood, mute, freshness, new-firing rules), adding only this one effect
// definition: CRITICAL, the siren, a banner, kept until Seen. Nothing here restarts anything: the button opens System's
// restart help (T-1519), which only ASKS the host watchdog.
import fx from './fx';
import {marketPhase} from '@/lib/poll-cadence';

export const SERVICE_EVENT = 'SERVICE_DOWN';
const SERVICE_EFFECT = Object.freeze({severity: 'critical', sound: 'siren', banner: true, hold: true, stopRelated: true,
  label: 'A service is down'});
/** alerts-fx's config plus the service effect (one definition, never a copy of a rule). */
export const PLAN_CFG = Object.freeze({...fx.CONFIG, events: Object.freeze({...fx.CONFIG.events, [SERVICE_EVENT]: SERVICE_EFFECT})});

const str = (v) => (v === null || v === undefined ? '' : String(v));

/** The service alerts of a view=alerts payload as alerts-fx candidate events (with their `service` block). */
export function serviceEvents(monitor, now) {
  const out = [];
  for (const a of Array.isArray(monitor?.alerts) ? monitor.alerts : []) {
    if (!a || str(a.event_type).toUpperCase() !== SERVICE_EVENT || !(a.alert_key || a.event_id) || !a.service) continue;
    const at = Date.parse(a.event_at);
    out.push({id: str(a.alert_key || a.event_id), event: SERVICE_EVENT, source: 'alert', type: SERVICE_EVENT,
      symbol: '', positionId: '', tradingsymbol: '', at: Number.isFinite(at) ? at : null,
      ageS: Number.isFinite(at) ? Math.max(0, (now - at) / 1000) : Infinity,
      dedupe: `service|${str(a.service.service)}`, detail: str(a.title), label: str(a.title), service: a.service});
  }
  return out;
}

/** alerts-fx plan of the service events in the caller's context; each effect keeps its `service` block. */
export function planServiceEffects(monitor, now, ctx) {
  const events = serviceEvents(monitor, now);
  if (!events.length) return [];
  const block = new Map(events.map((e) => [e.id, e.service]));
  return fx.plan(events, ctx, PLAN_CFG).map((e) => ({...e, service: block.get(e.id)}));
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
